"""Ecoute MQTT et ecrit dans InfluxDB (telemetrie + evenements de panne)."""
import json, argparse
import paho.mqtt.client as mqtt
from influxdb_client import InfluxDBClient, Point
from influxdb_client.client.write_api import SYNCHRONOUS
import config

p = argparse.ArgumentParser()
p.add_argument("--mqtt-host", default=config.MQTT_HOST)
p.add_argument("--influx-url", default=config.INFLUX_URL)
a = p.parse_args()

db = InfluxDBClient(url=a.influx_url, token=config.INFLUX_TOKEN, org=config.INFLUX_ORG)
w = db.write_api(write_options=SYNCHRONOUS)
TAGS = {"line": "line1", "asset": "conveyor1"}


def on_connect(c, u, flags, rc, props=None):
    print("MQTT connecte, abonnement a factory/line1/#")
    c.subscribe("factory/line1/#", qos=1)  # reabonnement apres reconnexion


def on_message(c, u, msg):
    if msg.topic.endswith("/control/fault"):
        return  # ce sont des commandes, pas des mesures
    try:
        d = json.loads(msg.payload)
        if msg.topic.endswith("/telemetry"):
            pt = Point("conveyor")
            for k, v in TAGS.items():
                pt = pt.tag(k, v)
            for k, v in d.items():
                if isinstance(v, (int, float)):
                    pt = pt.field(k, float(v))
        else:
            pt = Point("fault_event").tag("line", "line1") \
                .field("fault", d["fault"]).field("ramp_s", float(d.get("ramp_s", 0)))
        w.write(bucket=config.INFLUX_BUCKET, record=pt)
    except Exception as e:  # une erreur d'ecriture ne doit pas arreter le bridge
        print("Ecriture InfluxDB impossible :", e)


client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
client.reconnect_delay_set(min_delay=1, max_delay=30)
client.on_connect, client.on_message = on_connect, on_message
client.connect_async(a.mqtt_host, 1883, keepalive=10)
print("Bridge MQTT -> InfluxDB actif.")
client.loop_forever(retry_first_connection=True)
