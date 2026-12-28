"""Simulateur de convoyeur (ligne d'embouteillage) avec pannes progressives.

Topics MQTT :
  factory/line1/conveyor1/telemetry   -> JSON, publie a chaque tick
  factory/line1/events/fault          -> JSON, verite terrain (changement de panne)
  factory/line1/control/fault         -> JSON, commande d'injection (entree)

Commande d'injection : {"fault": "misalignment", "ramp_s": 300}  |  {"fault": "none"}
"""
import argparse, json, random, sys, time
from datetime import datetime, timezone
import paho.mqtt.client as mqtt
import config

T_TELEMETRY = "factory/line1/conveyor1/telemetry"
T_EVENT = "factory/line1/events/fault"
T_CONTROL = "factory/line1/control/fault"

FAULTS = {
    "misalignment": {"vib": 4.0, "cur": 0.8, "temp": 12.0},
    "overheat": {"vib": 0.2, "cur": 0.2, "temp": 35.0},
}


class Conveyor:
    def __init__(self, seed=42, ambient=22.0):
        self.rng = random.Random(seed)
        self.ambient = ambient
        self.temp = ambient + 18.0
        self.fault = "none"
        self.fault_t0 = 0.0
        self.ramp_s = 300.0
        self.t = 0.0

    def inject(self, fault, ramp_s=300.0):
        self.fault, self.fault_t0, self.ramp_s = fault, self.t, float(ramp_s)

    def severity(self):
        if self.fault == "none":
            return 0.0
        return min(1.0, (self.t - self.fault_t0) / self.ramp_s)

    def step(self, dt=1.0):
        self.t += dt
        s, g = self.severity(), FAULTS.get(self.fault, {"vib": 0, "cur": 0, "temp": 0})
        n = self.rng.gauss
        speed = 0.50 + n(0, 0.005)
        current = 2.0 + g["cur"] * s + n(0, 0.03)
        vib = 1.2 + g["vib"] * s + n(0, 0.08)
        temp_eq = self.ambient + 18.0 + 1.5 * (current - 2.0) + g["temp"] * s
        self.temp += (temp_eq - self.temp) * (dt / 60.0) + n(0, 0.03)
        throughput = max(0.0, 120 - 15 * s * (g["vib"] > 1) + n(0, 1.0))
        return {
            "ts": datetime.now(timezone.utc).isoformat(),
            "sim_time_s": round(self.t, 1),
            "motor_temp_c": round(self.temp, 2),
            "vibration_mm_s": round(vib, 3),
            "motor_current_a": round(current, 3),
            "belt_speed_m_s": round(speed, 3),
            "throughput_bpm": round(throughput, 1),
        }


def load_scenario(a):
    """Un scenario = une graine + une liste d'evenements {at_s, fault, ramp_s}."""
    if a.scenario:
        with open(a.scenario, encoding="utf-8") as f:
            sc = json.load(f)
    else:
        events = []
        if a.fault:
            events.append({"at_s": a.fault_start, "fault": a.fault, "ramp_s": a.ramp})
        sc = {"name": "ligne de commande", "seed": a.seed, "events": events}
    sc["events"] = sorted(sc.get("events", []), key=lambda e: e["at_s"])
    sc.setdefault("seed", a.seed)
    return sc


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--host", default=config.MQTT_HOST)
    p.add_argument("--rate", type=float, default=1.0, help="ticks simules par seconde reelle")
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--scenario", help="fichier JSON de scenario (ex: scenarios/misalignment_demo.json)")
    p.add_argument("--fault", choices=list(FAULTS), help="panne planifiee (sans scenario)")
    p.add_argument("--fault-start", type=float, default=120)
    p.add_argument("--ramp", type=float, default=300)
    p.add_argument("--dry-run", type=int, default=0, help="N ticks affiches sans MQTT")
    a = p.parse_args()

    sc = load_scenario(a)
    sim = Conveyor(seed=sc["seed"])
    pending = list(sc["events"])
    print(f"Scenario : {sc['name']} (seed {sc['seed']}, {len(pending)} evenement(s))", file=sys.stderr)

    client = None

    def apply(ev):
        sim.inject(ev["fault"], ev.get("ramp_s", 300))
        msg = {"event": "fault_change", "fault": sim.fault,
               "sim_time_s": sim.t, "ramp_s": sim.ramp_s}
        if client is not None:
            client.publish(T_EVENT, json.dumps(msg), qos=1)
        else:
            print(json.dumps(msg))

    def due():
        while pending and sim.t >= pending[0]["at_s"]:
            apply(pending.pop(0))

    if a.dry_run:
        for _ in range(a.dry_run):
            due()
            print(json.dumps(sim.step()))
        return

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    client.reconnect_delay_set(min_delay=1, max_delay=30)  # reconnexion automatique

    def on_connect(c, u, flags, rc, props=None):
        print("MQTT connecte." if rc == 0 else f"MQTT refuse ({rc})")
        c.subscribe(T_CONTROL, qos=1)  # reabonnement apres chaque reconnexion

    def on_disconnect(c, u, flags, rc, props=None):
        print("MQTT deconnecte, nouvelle tentative automatique...")

    def on_message(c, u, msg):
        try:
            cmd = json.loads(msg.payload)
            apply({"fault": cmd.get("fault", "none"), "ramp_s": cmd.get("ramp_s", 300)})
        except Exception as e:
            print("Commande invalide ignoree :", e)

    client.on_connect, client.on_disconnect, client.on_message = on_connect, on_disconnect, on_message
    client.connect_async(a.host, 1883, keepalive=10)  # ne plante pas si le broker n'est pas encore pret
    client.loop_start()
    print("Simulateur demarre. Ctrl+C pour arreter.")
    try:
        while True:
            due()
            data = sim.step()
            if client.is_connected():
                client.publish(T_TELEMETRY, json.dumps(data), qos=0)
            time.sleep(1.0 / a.rate)
    except KeyboardInterrupt:
        client.loop_stop()


if __name__ == "__main__":
    main()
