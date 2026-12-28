"""Ecoute MQTT et ecrit la telemetrie dans InfluxDB (fiche commune, section 6).

Bucket digital_twin ; measurement conveyor_telemetry ;
tags asset_id et scenario_id ; champs : les cinq signaux.
Le timestamp du message devient l'horodatage du point : une livraison QoS 1 en double
ecrase le meme point au lieu de creer un doublon.
"""
import json, argparse
from datetime import datetime
import paho.mqtt.client as mqtt
from influxdb_client import InfluxDBClient, Point, WritePrecision
from influxdb_client.client.write_api import SYNCHRONOUS
import config

T_TELEMETRY = "plant/line1/conveyor2/drive/telemetry"
SIGNALS = ["motor_temp", "vibration_rms", "motor_current", "belt_speed", "throughput"]


def to_point(d):
    pt = Point("conveyor_telemetry") \
        .tag("asset_id", d.get("asset_id", "conveyor2_drive")) \
        .tag("scenario_id", d.get("scenario_id", "unknown"))
    n = 0
    for s in SIGNALS:
        v = d.get(s)
        if v is not None:  # valeur manquante = null : on n'ecrit jamais 0
            pt = pt.field(s, float(v))
            n += 1
    if n == 0:
        return None
    return pt.time(datetime.fromisoformat(d["timestamp"].replace("Z", "+00:00")), WritePrecision.MS)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--mqtt-host", default=config.MQTT_HOST)
    p.add_argument("--influx-url", default=config.INFLUX_URL)
    a = p.parse_args()

    db = InfluxDBClient(url=a.influx_url, token=config.INFLUX_TOKEN, org=config.INFLUX_ORG)
    w = db.write_api(write_options=SYNCHRONOUS)

    def on_connect(c, u, flags, rc, props=None):
        print("MQTT connecte, abonnement a", T_TELEMETRY)
        c.subscribe(T_TELEMETRY, qos=1)

    def on_message(c, u, msg):
        try:
            pt = to_point(json.loads(msg.payload))
            if pt is not None:
                w.write(bucket=config.INFLUX_BUCKET, record=pt)
        except Exception as e:  # une erreur d'ecriture ne doit pas arreter le pont
            print("Ecriture InfluxDB impossible :", e)

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    client.reconnect_delay_set(min_delay=1, max_delay=30)
    client.on_connect, client.on_message = on_connect, on_message
    client.connect_async(a.mqtt_host, 1883, keepalive=10)
    print("Bridge MQTT -> InfluxDB actif.")
    client.loop_forever(retry_first_connection=True)


if __name__ == "__main__":
    main()
