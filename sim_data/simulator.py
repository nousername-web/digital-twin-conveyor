"""Simulateur Conveyor 2 drive (moteur + reducteur + courroie).

Conforme a la "Fiche de reference commune v0.1" et a l'addendum
"Conveyor2_Diagnostic_AI_Contracts_V1".

  Topic de donnees  : plant/line1/conveyor2/drive/telemetry  (QoS 1, 1 message/s)
  Topic de commande : plant/line1/conveyor2/drive/control    (QoS 1)

Commandes (JSON) :
  {"command": "start", "scenario_id": "S1", "onset_delay_s": 30, "ramp_s": 180, "seed": 42}
  {"command": "stop"}    -> arrete le scenario ; plus de telemetrie jusqu'a start ou reset
  {"command": "reset"}   -> retour a S0 (etat sain), la telemetrie continue
"""
import argparse, json, random, sys, time
from datetime import datetime, timedelta, timezone
import paho.mqtt.client as mqtt
import config

ASSET_ID = "conveyor2_drive"
T_TELEMETRY = "plant/line1/conveyor2/drive/telemetry"
T_CONTROL = "plant/line1/conveyor2/drive/control"

# signal : (baseline, bruit gaussien ecart-type)  -- fiche section 3
BASELINE = {
    "motor_temp": (55.0, 0.3),
    "vibration_rms": (1.8, 0.08),
    "motor_current": (4.5, 0.08),
    "belt_speed": (0.50, 0.005),
    "throughput": (120.0, 1.5),
}
UNITS = {"motor_temp": "°C", "vibration_rms": "mm/s RMS", "motor_current": "A",
         "belt_speed": "m/s", "throughput": "units/min"}
DECIMALS = {"motor_temp": 2, "vibration_rms": 3, "motor_current": 3, "belt_speed": 3, "throughput": 1}

# Effets : signal -> (ecart en fin de derive, exposant de la courbe)  -- fiche section 4
EFFECTS = {
    "bearing_wear": {                      # S1 : 1,8 -> 5,4 / 55 -> 67 / 4,5 -> 4,8
        "vibration_rms": (3.6, 1.5),       # courbe qui accelere legerement
        "motor_temp": (12.0, 1.0),         # monte doucement
        "motor_current": (0.3, 1.0),
    },
    "temp_sensor_drift": {                 # S2 : temperature MESUREE 55 -> 73, derive lineaire
        "motor_temp": (18.0, 1.0),
    },
}
SCENARIOS = {"S0": [], "S1": ["bearing_wear"], "S2": ["temp_sensor_drift"],
             "S3": ["bearing_wear", "temp_sensor_drift"]}


def iso_ms(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z"


class Conveyor2:
    def __init__(self, scenario_id="S0", onset=30.0, ramp=180.0, seed=42):
        self.seq = 0
        self.running = True
        self.start(scenario_id, onset, ramp, seed)

    def start(self, scenario_id="S0", onset=30.0, ramp=180.0, seed=42):
        if scenario_id not in SCENARIOS:
            raise ValueError(f"scenario_id inconnu : {scenario_id}")
        self.scenario_id, self.onset, self.ramp = scenario_id, float(onset), float(ramp)
        self.rng = random.Random(seed)
        self.t = 0.0
        self.running = True

    def severity(self):
        """0 avant le delai de demarrage, puis monte lineairement de 0 a 1, puis plateau."""
        if self.t <= self.onset:
            return 0.0
        return min(1.0, (self.t - self.onset) / self.ramp)

    def step(self, when=None):
        self.t += 1.0
        self.seq += 1
        s = self.severity()
        when = when or datetime.now(timezone.utc)
        msg = {"timestamp": iso_ms(when), "seq": self.seq, "asset_id": ASSET_ID,
               "scenario_id": self.scenario_id}
        for sig, (base, sd) in BASELINE.items():
            v = base + self.rng.gauss(0, sd)
            for comp in SCENARIOS[self.scenario_id]:
                if sig in EFFECTS[comp]:
                    delta, expo = EFFECTS[comp][sig]
                    v += delta * s ** expo
            msg[sig] = round(v, DECIMALS[sig])
        msg["units"] = dict(UNITS)
        return msg


def handle_command(sim, cmd):
    c = cmd.get("command")
    if c == "start":
        sim.start(cmd.get("scenario_id", "S0"), cmd.get("onset_delay_s", 30),
                  cmd.get("ramp_s", 180), cmd.get("seed", 42))
        return f"start {sim.scenario_id}"
    if c == "stop":
        sim.running = False
        return "stop"
    if c == "reset":
        sim.start("S0")
        return "reset (S0)"
    raise ValueError(f"commande inconnue : {c}")


SYNTH_START = datetime(2026, 1, 1, tzinfo=timezone.utc)  # horodatage fixe pour les fichiers de rejeu


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--host", default=config.MQTT_HOST)
    p.add_argument("--scenario-id", default="S0", choices=list(SCENARIOS))
    p.add_argument("--onset", type=float, default=30, help="onset_delay_s")
    p.add_argument("--ramp", type=float, default=180, help="ramp_s")
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--rate", type=float, default=1.0, help="messages par seconde reelle")
    p.add_argument("--duration", type=int, default=0, help="arret apres N messages (0 = infini)")
    p.add_argument("--dry-run", type=int, default=0, help="genere N messages sans MQTT")
    p.add_argument("--out", help="avec --dry-run : ecrit un fichier de rejeu JSONL")
    p.add_argument("--replay", help="rejoue un fichier JSONL sur MQTT")
    a = p.parse_args()

    sim = Conveyor2(a.scenario_id, a.onset, a.ramp, a.seed)

    if a.dry_run:
        lines = [json.dumps(sim.step(SYNTH_START + timedelta(seconds=i)), ensure_ascii=False)
                 for i in range(a.dry_run)]
        if a.out:
            with open(a.out, "w", encoding="utf-8") as f:
                f.write("\n".join(lines) + "\n")
            print(f"{len(lines)} messages ecrits dans {a.out}")
        else:
            print("\n".join(lines))
        return

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    client.reconnect_delay_set(min_delay=1, max_delay=30)

    def on_connect(c, u, flags, rc, props=None):
        print("MQTT connecte." if rc == 0 else f"MQTT refuse ({rc})")
        c.subscribe(T_CONTROL, qos=1)

    def on_disconnect(c, u, flags, rc, props=None):
        print("MQTT deconnecte, nouvelle tentative automatique...")

    def on_message(c, u, msg):
        try:
            print("Commande :", handle_command(sim, json.loads(msg.payload)))
        except Exception as e:
            print("Commande invalide ignoree :", e)

    client.on_connect, client.on_disconnect, client.on_message = on_connect, on_disconnect, on_message
    client.connect_async(a.host, 1883, keepalive=10)
    client.loop_start()

    replay = None
    if a.replay:
        with open(a.replay, encoding="utf-8") as f:
            replay = [json.loads(l) for l in f if l.strip()]
    print(f"Simulateur demarre ({'rejeu ' + a.replay if replay else a.scenario_id}). Ctrl+C pour arreter.")
    sent = 0
    try:
        while True:
            if replay is not None:
                if sent >= len(replay):
                    break
                msg = dict(replay[sent])
                msg["timestamp"], msg["seq"] = iso_ms(datetime.now(timezone.utc)), sent + 1
            elif sim.running:
                msg = sim.step()
            else:
                time.sleep(0.2)
                continue
            if client.is_connected():
                client.publish(T_TELEMETRY, json.dumps(msg, ensure_ascii=False), qos=1)
            sent += 1
            if a.duration and sent >= a.duration:
                break
            time.sleep(1.0 / a.rate)
    except KeyboardInterrupt:
        pass
    time.sleep(0.5)
    client.loop_stop()
    print("Simulateur arrete.")


if __name__ == "__main__":
    main()
