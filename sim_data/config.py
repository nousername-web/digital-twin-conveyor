"""Lit le fichier .env (sans bibliotheque externe) et expose la configuration."""
import os
from pathlib import Path


def _load_env():
    f = Path(__file__).with_name(".env")
    if f.exists():
        for line in f.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


_load_env()
INFLUX_TOKEN = os.environ.get("INFLUX_TOKEN", "")
INFLUX_URL = os.environ.get("INFLUX_URL", "http://localhost:8086")
INFLUX_ORG = os.environ.get("INFLUX_ORG", "twin")
INFLUX_BUCKET = os.environ.get("INFLUX_BUCKET", "digital_twin")
MQTT_HOST = os.environ.get("MQTT_HOST", "localhost")
