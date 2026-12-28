"""Configuration du cockpit : variables d'environnement ou fichier .env."""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Mapping, Optional

from dotenv import load_dotenv

TELEMETRY_MODES = ("mock", "mqtt")
API_MODES = ("mock", "real")
SIMULATOR_PROFILES = ("standard", "bloc_a")


@dataclass(frozen=True)
class Settings:
    telemetry_mode: str
    api_mode: str
    simulator_profile: str
    asset_id: str
    mqtt_host: str
    mqtt_port: int
    topic_telemetry: str
    topic_control: str
    topic_events: str
    api_base_url: str
    api_timeout_s: float
    window_minutes: int
    enable_s3: bool


def _as_bool(value: str) -> bool:
    return value.strip().lower() in {"1", "true", "yes", "oui", "on"}


def load_settings(env: Optional[Mapping[str, str]] = None) -> Settings:
    """Lit la configuration. `env` permet de tester sans toucher à l'environnement."""
    if env is None:
        load_dotenv()
        env = os.environ

    telemetry_mode = env.get("TELEMETRY_MODE", "mock").strip().lower()
    api_mode = env.get("API_MODE", "mock").strip().lower()
    simulator_profile = env.get("SIMULATOR_PROFILE", "standard").strip().lower()
    if telemetry_mode not in TELEMETRY_MODES:
        raise ValueError(f"TELEMETRY_MODE doit valoir l'une de {TELEMETRY_MODES}, reçu : {telemetry_mode!r}")
    if api_mode not in API_MODES:
        raise ValueError(f"API_MODE doit valoir l'une de {API_MODES}, reçu : {api_mode!r}")
    if simulator_profile not in SIMULATOR_PROFILES:
        raise ValueError(f"SIMULATOR_PROFILE doit valoir l'une de {SIMULATOR_PROFILES}, reçu : {simulator_profile!r}")

    if simulator_profile == "bloc_a":
        def_tel = "factory/line1/conveyor1/telemetry"
        def_ctrl = "factory/line1/control/fault"
        def_ev = "factory/line1/events/fault"
    else:
        def_tel = "plant/line1/conveyor2/drive/telemetry"
        def_ctrl = "plant/line1/conveyor2/drive/control"
        def_ev = ""

    return Settings(
        telemetry_mode=telemetry_mode,
        api_mode=api_mode,
        simulator_profile=simulator_profile,
        asset_id=env.get("ASSET_ID", "conveyor2_drive"),
        mqtt_host=env.get("MQTT_HOST", "localhost"),
        mqtt_port=int(env.get("MQTT_PORT", "1883")),
        topic_telemetry=env.get("TOPIC_TELEMETRY", def_tel),
        topic_control=env.get("TOPIC_CONTROL", def_ctrl),
        topic_events=env.get("TOPIC_EVENTS", def_ev),
        api_base_url=env.get("API_BASE_URL", "http://localhost:8000"),
        api_timeout_s=float(env.get("API_TIMEOUT_S", "40")),
        window_minutes=int(env.get("WINDOW_MINUTES", "5")),
        enable_s3=_as_bool(env.get("ENABLE_S3", "false")),
    )
