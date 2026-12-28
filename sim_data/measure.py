"""Mesures du bloc A pour le rapport.

Lance Docker, le bridge et le simulateur, ecoute MQTT pendant N secondes, puis calcule :
  1. la fiabilite du flux (messages recus / attendus, ecarts entre messages),
  2. la latence simulateur -> MQTT,
  3. le delai entre le debut d'une panne et le moment ou elle est visible dans les donnees,
  4. la coherence MQTT <-> InfluxDB (aucun message perdu par le bridge ?).

Usage : python measure.py --scenario-id S1 --duration 300
"""
import argparse, json, statistics as st, subprocess, sys, time, urllib.request
from datetime import datetime, timezone, timedelta
from pathlib import Path
import config

SIGNALS = ["motor_temp", "vibration_rms", "motor_current", "throughput"]
T_TEL = "plant/line1/conveyor2/drive/telemetry"


def pct(vals, p):
    s = sorted(vals)
    return s[min(len(s) - 1, int(round(p / 100 * (len(s) - 1))))]


def analyze(rows, events):
    """rows : [{sim_t, recv, lat_ms, v:{signal:valeur}}], events : [{fault, sim_time_s}]"""
    uniq = {}
    for r in rows:
        uniq.setdefault(r["sim_t"], r)
    rows = [uniq[k] for k in sorted(uniq)]
    out = {}
    expected = int(round(rows[-1]["sim_t"] - rows[0]["sim_t"])) + 1
    out["flux"] = {
        "messages_recus": len(rows),
        "messages_attendus": expected,
        "perte_pct": round(100 * (1 - len(rows) / expected), 2),
    }
    gaps = [rows[i + 1]["recv"] - rows[i]["recv"] for i in range(len(rows) - 1)]
    out["flux"]["ecart_moyen_s"] = round(st.mean(gaps), 3)
    out["flux"]["ecart_max_s"] = round(max(gaps), 3)
    lat = [r["lat_ms"] for r in rows]
    out["latence_ms"] = {"moyenne": round(st.mean(lat), 2), "p95": round(pct(lat, 95), 2),
                         "max": round(max(lat), 2)}

    det = []
    evs = sorted(events, key=lambda e: e["sim_time_s"])
    for k, ev in enumerate(evs):
        if ev["fault"] == "none":
            continue
        te = ev["sim_time_s"]
        tend = evs[k + 1]["sim_time_s"] if k + 1 < len(evs) else float("inf")
        before = [r for r in rows if te - 10 <= r["sim_t"] < te]
        after = [r for r in rows if te < r["sim_t"] <= tend]
        for sig in SIGNALS:
            if len(before) < 5:
                continue
            vals = [r["v"][sig] for r in before]
            m, s = st.mean(vals), st.pstdev(vals)
            thr = max(3 * s, 0.05 * abs(m))  # 3 ecarts-types ou 5 % de la valeur normale
            streak, first, found = 0, None, None
            for r in after:
                if abs(r["v"][sig] - m) > thr:
                    streak += 1
                    first = first if streak > 1 else r["sim_t"]
                    if streak == 3:  # 3 mesures de suite hors seuil
                        found = first - te
                        break
                else:
                    streak, first = 0, None
            peak = max((abs(r["v"][sig] - m) for r in after), default=0)
            det.append({"panne": ev["fault"], "debut_s": te, "signal": sig,
                        "seuil": round(thr, 3), "delai_detection_s": found,
                        "ecart_max": round(peak, 2)})
    out["detection"] = det
    return out


def influx_count(t0, t1):
    try:
        from influxdb_client import InfluxDBClient
        c = InfluxDBClient(url=config.INFLUX_URL, token=config.INFLUX_TOKEN, org=config.INFLUX_ORG)
        f = lambda d: d.strftime("%Y-%m-%dT%H:%M:%SZ")
        q = (f'from(bucket:"{config.INFLUX_BUCKET}") |> range(start: {f(t0)}, stop: {f(t1)}) '
             f'|> filter(fn:(r)=> r._measurement=="conveyor_telemetry" and r._field=="vibration_rms") |> count()')
        return sum(rec.get_value() for t in c.query_api().query(q) for rec in t.records)
    except Exception as e:
        print("Comptage InfluxDB impossible :", e)
        return None


def wait_influx():
    for _ in range(60):
        try:
            urllib.request.urlopen(config.INFLUX_URL + "/health", timeout=2)
            return True
        except Exception:
            time.sleep(2)
    return False


def markdown(res, scenario, duration, n_influx):
    L = [f"# Mesures du bloc A (scenario {scenario}, {duration} s)", "",
         "## Fiabilite du flux", "", "| Mesure | Valeur |", "|---|---|"]
    f = res["flux"]
    L += [f"| Messages recus / attendus | {f['messages_recus']} / {f['messages_attendus']} |",
          f"| Perte | {f['perte_pct']} % |",
          f"| Ecart moyen entre messages | {f['ecart_moyen_s']} s |",
          f"| Ecart maximum | {f['ecart_max_s']} s |"]
    if n_influx is not None:
        L.append(f"| Points dans InfluxDB (meme periode) | {n_influx} |")
    l = res["latence_ms"]
    L += ["", "## Latence simulateur -> MQTT", "", "| Moyenne | 95e percentile | Maximum |", "|---|---|---|",
          f"| {l['moyenne']} ms | {l['p95']} ms | {l['max']} ms |", "",
          "## Delai de detection des pannes", "",
          "Delai entre le debut de la panne et le moment ou 3 mesures de suite sortent du seuil "
          "(3 ecarts-types ou 5 % de la valeur normale).", "",
          "| Panne | Debut (s) | Signal | Seuil | Delai | Ecart max |", "|---|---|---|---|---|---|"]
    for d in res["detection"]:
        dl = f"{d['delai_detection_s']:.0f} s" if d["delai_detection_s"] is not None else "non detecte"
        L.append(f"| {d['panne']} | {d['debut_s']:.0f} | {d['signal']} | {d['seuil']} | {dl} | {d['ecart_max']} |")
    return "\n".join(L) + "\n"


def main():
    import paho.mqtt.client as mqtt
    p = argparse.ArgumentParser()
    p.add_argument("--scenario-id", default="S1", choices=["S0", "S1", "S2", "S3"])
    p.add_argument("--onset", type=float, default=30)
    p.add_argument("--ramp", type=float, default=180)
    p.add_argument("--duration", type=int, default=300, help="duree de mesure en secondes")
    a = p.parse_args()

    print("1/4 Docker...")
    subprocess.run(["docker", "compose", "up", "-d"], check=True)
    if not wait_influx():
        sys.exit("InfluxDB ne repond pas.")

    rows, events = [], []

    def on_connect(c, u, fl, rc, pr=None):
        c.subscribe(T_TEL, qos=1)

    def on_message(c, u, msg):
        now = datetime.now(timezone.utc)
        d = json.loads(msg.payload)
        sent = datetime.fromisoformat(d["timestamp"].replace("Z", "+00:00"))
        rows.append({"sim_t": d["seq"], "recv": now.timestamp(),
                     "lat_ms": (now - sent).total_seconds() * 1000,
                     "v": {s: d[s] for s in SIGNALS}})

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    client.on_connect, client.on_message = on_connect, on_message
    client.connect(config.MQTT_HOST, 1883)
    client.loop_start()

    print("2/4 Lancement du bridge et du simulateur...")
    bridge = subprocess.Popen([sys.executable, "bridge_influx.py"], stdout=subprocess.DEVNULL)
    time.sleep(3)
    t0 = datetime.now(timezone.utc) - timedelta(seconds=1)
    sim = subprocess.Popen([sys.executable, "simulator.py", "--scenario-id", a.scenario_id,
                            "--onset", str(a.onset), "--ramp", str(a.ramp), "--seed", "42"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    print(f"3/4 Mesure pendant {a.duration} s (ne ferme pas le terminal)...")
    try:
        for i in range(a.duration):
            time.sleep(1)
            if (i + 1) % 30 == 0:
                print(f"   {i + 1}/{a.duration} s, {len(rows)} messages recus")
    except KeyboardInterrupt:
        print("Interrompu : calcul sur les donnees deja recues.")
    sim.terminate()
    time.sleep(3)
    t1 = datetime.now(timezone.utc) + timedelta(seconds=1)
    bridge.terminate()
    client.loop_stop()

    if len(rows) < 20:
        sys.exit("Trop peu de donnees recues. Verifie Docker et relance.")
    print("4/4 Calcul des resultats...")
    # verite terrain : la panne commence a onset_delay_s (temps = numero de message, 1 Hz)
    events = [] if a.scenario_id == "S0" else [{"fault": a.scenario_id, "sim_time_s": a.onset}]
    res = analyze(rows, events)
    n_influx = influx_count(t0, t1)
    md = markdown(res, a.scenario_id, a.duration, n_influx)
    stamp = datetime.now().strftime("%Y%m%d_%H%M")
    Path("results").mkdir(exist_ok=True)
    Path(f"results/mesures_{stamp}.md").write_text(md, encoding="utf-8")
    Path(f"results/mesures_{stamp}.json").write_text(
        json.dumps({"mqtt": res, "influx_points": n_influx}, indent=2), encoding="utf-8")
    print("\n" + md)
    print(f"Fichiers enregistres dans results/mesures_{stamp}.md et .json")


if __name__ == "__main__":
    main()
