"""Télémétrie du Conveyor 2 drive.

Deux sources interchangeables, avec la même interface :

* `MockTelemetrySource` : générateur local qui suit la fiche de référence commune
  (baselines, bruit gaussien, S1/S2/S3). Il sert à tester le cockpit tant que le
  simulateur de A n'est pas prêt. Il ne REMPLACE PAS le simulateur de A.
* `MqttTelemetrySource` : s'abonne au topic de télémétrie, dédoublonne sur `seq`
  (QoS 1 peut livrer deux fois) et publie les commandes sur le topic de contrôle.

Toutes les valeurs sont synthétiques.
"""
from __future__ import annotations

import json
import math
import os
import random
import threading
import time
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable, Optional

# --------------------------------------------------------------------------- #
# Constantes de la fiche de référence commune (section 3 et 4)
# --------------------------------------------------------------------------- #
SIGNALS = ("motor_temp", "vibration_rms", "motor_current", "belt_speed", "throughput")
CRITICAL_SIGNALS = ("vibration_rms", "motor_temp")

BASELINES = {
    "motor_temp": 55.0,
    "vibration_rms": 1.8,
    "motor_current": 4.5,
    "belt_speed": 0.50,
    "throughput": 120.0,
}
NOISE_SD = {
    "motor_temp": 0.3,
    "vibration_rms": 0.08,
    "motor_current": 0.08,
    "belt_speed": 0.005,
    "throughput": 1.5,
}
UNITS = {
    "motor_temp": "°C",
    "vibration_rms": "mm/s RMS",
    "motor_current": "A",
    "belt_speed": "m/s",
    "throughput": "units/min",
}
LABELS = {
    "motor_temp": "Température moteur",
    "vibration_rms": "Vibration",
    "motor_current": "Courant moteur",
    "belt_speed": "Vitesse de la courroie",
    "throughput": "Cadence",
}
SCENARIOS = {
    "S0": "normal",
    "S1": "usure de roulement",
    "S2": "dérive du capteur de température",
    "S3": "S1 et S2 combinés (optionnel)",
}
DEFAULT_ONSET_S = 30
DEFAULT_RAMP_S = 180
DEFAULT_SEED = 42

# Profil aligné sur le contrat réel livré par le Bloc A (sim_data)
BLOC_A_FIELD_MAP = {
    "motor_temp": "motor_temp_c",
    "vibration_rms": "vibration_mm_s",
    "motor_current": "motor_current_a",
    "belt_speed": "belt_speed_m_s",
    "throughput": "throughput_bpm",
}

PROFILES = {
    "standard": {
        "baselines": BASELINES,
        "noise_sd": NOISE_SD,
        "units": UNITS,
        "scenarios": SCENARIOS,
        "short_scenarios": {"S0": "normal", "S1": "roulement", "S2": "capteur temp.", "S3": "combiné"},
        "default_ramp_s": DEFAULT_RAMP_S,
        "normal_id": "S0",
    },
    "bloc_a": {
        "baselines": {
            "motor_temp": 40.0,
            "vibration_rms": 1.2,
            "motor_current": 2.0,
            "belt_speed": 0.50,
            "throughput": 120.0,
        },
        "noise_sd": {
            "motor_temp": 0.3,
            "vibration_rms": 0.08,
            "motor_current": 0.03,
            "belt_speed": 0.005,
            "throughput": 1.0,
        },
        "units": {
            "motor_temp": "°C",
            "vibration_rms": "mm/s",
            "motor_current": "A",
            "belt_speed": "m/s",
            "throughput": "bouteilles/min",
        },
        "scenarios": {
            "none": "fonctionnement normal",
            "misalignment": "désalignement",
            "overheat": "surchauffe",
        },
        "short_scenarios": {"none": "normal", "misalignment": "désalignement", "overheat": "surchauffe"},
        "default_ramp_s": 120,
        "normal_id": "none",
    },
}


def get_profile(name: str = "standard") -> dict:
    return PROFILES.get(name, PROFILES["standard"])


# --------------------------------------------------------------------------- #
# Message de télémétrie
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Sample:
    timestamp: datetime
    seq: int
    values: dict
    scenario_id: Optional[str] = None  # étiquette de test : ne JAMAIS l'envoyer à l'API de diagnostic


def parse_iso(value: str) -> datetime:
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def parse_telemetry_message(payload) -> Sample:
    """Décode un message JSON : format fiche commune OU format réel Bloc A (`sim_data`).
    `null` ou signal absent -> None (jamais 0)."""
    if isinstance(payload, (bytes, bytearray)):
        payload = payload.decode("utf-8")
    data = json.loads(payload)
    is_bloc_a = "ts" in data or any(k in data for k in BLOC_A_FIELD_MAP.values())
    values = {}
    for name in SIGNALS:
        raw = data.get(BLOC_A_FIELD_MAP[name]) if is_bloc_a else data.get(name)
        if raw is None and is_bloc_a:
            raw = data.get(name)
        ok = isinstance(raw, (int, float)) and not isinstance(raw, bool) and math.isfinite(raw)
        values[name] = float(raw) if ok else None

    ts_raw = data["ts"] if "ts" in data else data["timestamp"]
    seq_raw = data["sim_time_s"] if ("sim_time_s" in data and "seq" not in data) else data["seq"]
    return Sample(
        timestamp=parse_iso(ts_raw),
        seq=int(round(float(seq_raw))),
        values=values,
        scenario_id=data.get("scenario_id"),
    )


def build_bloc_a_command(command: str, fault: Optional[str] = None, ramp_s: int = 120) -> dict:
    """Construit une commande au format réel du Bloc A (`factory/line1/control/fault`)."""
    valid_faults = PROFILES["bloc_a"]["scenarios"]
    if command == "start":
        if fault not in valid_faults:
            raise ValueError(f"panne Bloc A inconnue : {fault!r}")
        if fault == "none":
            return {"fault": "none"}
        if ramp_s <= 0:
            raise ValueError("ramp_s doit être > 0")
        return {"fault": fault, "ramp_s": int(ramp_s)}
    if command in ("stop", "reset"):
        return {"fault": "none"}
    raise ValueError(f"commande inconnue : {command!r}")


# --------------------------------------------------------------------------- #
# Commandes (section 7 de la fiche)
# --------------------------------------------------------------------------- #
@dataclass
class CommandResult:
    ok: bool
    message: str
    payload: dict
    topic: Optional[str] = None


def build_command(
    command: str,
    scenario_id: Optional[str] = None,
    onset_delay_s: int = DEFAULT_ONSET_S,
    ramp_s: int = DEFAULT_RAMP_S,
    seed: int = DEFAULT_SEED,
) -> dict:
    """Construit un message de commande conforme à la fiche, ou lève ValueError."""
    if command == "start":
        if scenario_id not in SCENARIOS:
            raise ValueError(f"scenario_id inconnu : {scenario_id!r}")
        if onset_delay_s < 0:
            raise ValueError("onset_delay_s doit être >= 0")
        if ramp_s <= 0:
            raise ValueError("ramp_s doit être > 0")
        return {
            "command": "start",
            "scenario_id": scenario_id,
            "onset_delay_s": int(onset_delay_s),
            "ramp_s": int(ramp_s),
            "seed": int(seed),
        }
    if command in ("stop", "reset"):
        return {"command": command}
    raise ValueError(f"commande inconnue : {command!r}")


# --------------------------------------------------------------------------- #
# Base commune : tampon de mesures
# --------------------------------------------------------------------------- #
class _BufferedSource:
    mode = "base"

    def __init__(self, max_samples: int = 1800):
        self._buf: deque = deque(maxlen=max_samples)
        self._lock = threading.Lock()

    def samples(self, last_seconds: Optional[int] = None) -> list:
        """Mesures en ordre chronologique ; `last_seconds` = fenêtre glissante
        calculée à partir du dernier horodatage reçu (insensible au décalage d'horloge)."""
        with self._lock:
            data = list(self._buf)
        if last_seconds is None or not data:
            return data
        cutoff = data[-1].timestamp.timestamp() - last_seconds
        return [s for s in data if s.timestamp.timestamp() > cutoff]

    def latest(self) -> Optional[Sample]:
        with self._lock:
            return self._buf[-1] if self._buf else None


# --------------------------------------------------------------------------- #
# Source simulée localement
# --------------------------------------------------------------------------- #
def scenario_offsets(scenario_id: str, p: float) -> dict:
    """Écart à la baseline pour la progression p (0 -> 1) de la dérive.

    Standard : S1 (vibration 1,8->5,4, temp +12, courant +0,3), S2 (temp +18).
    Bloc A   : misalignment (vib +4,0, courant +0,8, temp +13, débit -15),
               overheat (temp +35, vib +0,2, courant +0,2).
    """
    off = {name: 0.0 for name in SIGNALS}
    if scenario_id in ("S1", "S3"):
        off["vibration_rms"] += (5.4 - 1.8) * p**1.5
        off["motor_temp"] += 12.0 * p**1.2
        off["motor_current"] += 0.3 * p
    if scenario_id in ("S2", "S3"):
        off["motor_temp"] += 18.0 * p
    if scenario_id == "misalignment":
        off["vibration_rms"] += 4.0 * p
        off["motor_current"] += 0.8 * p
        off["motor_temp"] += 13.2 * p
        off["throughput"] -= 15.0 * p
    if scenario_id == "overheat":
        off["vibration_rms"] += 0.2 * p
        off["motor_current"] += 0.2 * p
        off["motor_temp"] += 35.3 * p
    return off


class MockTelemetrySource(_BufferedSource):
    """Générateur local, 1 mesure par seconde, reproductible grâce au `seed`."""

    mode = "mock"
    connected = True

    def __init__(self, asset_id: str = "conveyor2_drive", max_samples: int = 1800,
                 clock: Callable[[], float] = time.time, profile: str = "standard"):
        super().__init__(max_samples)
        self.asset_id = asset_id
        self.profile = profile
        self._prof = get_profile(profile)
        self._normal_id = self._prof["normal_id"]
        self._clock = clock
        self._seq = 0
        self._next_t: Optional[float] = None
        self._last_t: Optional[float] = None
        self._rng = random.Random(DEFAULT_SEED)
        self._scenario = self._normal_id
        self._running = False
        self._start_t = 0.0
        self._onset = DEFAULT_ONSET_S if profile == "standard" else 0
        self._ramp = self._prof["default_ramp_s"]
        self.dropped_signals: set = set()  # test : ces signaux sont émis à null

    # -- génération ---------------------------------------------------------- #
    def poll(self) -> None:
        """Génère les mesures des secondes écoulées depuis le dernier appel."""
        now = self._clock()
        with self._lock:
            if self._next_t is None:
                self._next_t = math.floor(now)
            backlog = self._buf.maxlen or 1800
            if now - self._next_t > backlog:
                self._next_t = math.floor(now) - backlog
            while self._next_t <= now:
                self._buf.append(self._make_sample(self._next_t))
                self._last_t = self._next_t
                self._next_t += 1

    def _progress(self, t: float) -> float:
        if not self._running or self._scenario == self._normal_id:
            return 0.0
        return min(1.0, max(0.0, (t - self._start_t - self._onset) / self._ramp))

    def _make_sample(self, t: float) -> Sample:
        p = self._progress(t)
        active = self._scenario if self._running else self._normal_id
        offsets = scenario_offsets(active, p)
        bases, noises = self._prof["baselines"], self._prof["noise_sd"]
        values = {}
        for name in SIGNALS:
            raw = bases[name] + offsets[name] + self._rng.gauss(0.0, noises[name])
            values[name] = None if name in self.dropped_signals else round(raw, 3)
        self._seq += 1
        return Sample(
            timestamp=datetime.fromtimestamp(t, tz=timezone.utc),
            seq=self._seq,
            values=values,
            scenario_id=active,
        )

    # -- commandes ----------------------------------------------------------- #
    def send(self, command: dict) -> CommandResult:
        self.poll()  # fige le passé sous l'ancien scénario
        with self._lock:
            if "fault" in command:
                fault = command["fault"]
                self._scenario = fault
                self._running = fault != "none"
                self._start_t = self._next_t if self._next_t is not None else math.floor(self._clock())
                self._onset = 0
                self._ramp = max(1.0, float(command.get("ramp_s", self._prof["default_ramp_s"])))
            else:
                kind = command.get("command")
                if kind == "start":
                    self._scenario = command["scenario_id"]
                    self._running = self._scenario != self._normal_id
                    self._start_t = self._next_t if self._next_t is not None else math.floor(self._clock())
                    self._onset = command.get("onset_delay_s", DEFAULT_ONSET_S)
                    self._ramp = command.get("ramp_s", DEFAULT_RAMP_S)
                    self._rng = random.Random(command.get("seed", DEFAULT_SEED))
                elif kind in ("stop", "reset"):
                    self._scenario, self._running = self._normal_id, False
                    if kind == "reset":
                        self._rng = random.Random(DEFAULT_SEED)
                else:
                    return CommandResult(False, f"Commande inconnue : {kind!r}", command)
        return CommandResult(True, "Commande appliquée au simulateur local (mock).", command)

    # -- état ---------------------------------------------------------------- #
    def status(self) -> dict:
        with self._lock:
            last_t = self._last_t if self._last_t is not None else self._start_t
            elapsed = max(0.0, last_t - self._start_t) if self._running else 0.0
            p = self._progress(last_t)
            if not self._running:
                phase = "aucun scénario actif"
            elif elapsed < self._onset:
                phase = "délai avant la dérive"
            elif p < 1.0:
                phase = "dérive en cours"
            else:
                phase = "plateau"
            return {
                "scenario_id": self._scenario if self._running else self._normal_id,
                "running": self._running,
                "phase": phase,
                "progress": p,
                "elapsed_s": elapsed,
            }

    def age_s(self) -> Optional[float]:
        return 0.0


# --------------------------------------------------------------------------- #
# Source MQTT (simulateur réel de A)
# --------------------------------------------------------------------------- #
class MqttTelemetrySource(_BufferedSource):
    mode = "mqtt"

    def __init__(self, host: str, port: int, topic_telemetry: str, topic_control: str,
                 max_samples: int = 1800, topic_events: str = "", profile: str = "standard"):
        super().__init__(max_samples)
        import paho.mqtt.client as mqtt  # import tardif : le mode mock n'en a pas besoin

        self._mqtt = mqtt
        self.host, self.port = host, port
        self.topic_telemetry = topic_telemetry
        self.topic_control = topic_control
        self.topic_events = topic_events
        self.profile = profile
        self.connected = False
        self.stats = {"received": 0, "duplicates": 0, "lost": 0, "invalid": 0}
        self._recent: deque = deque(maxlen=60)
        self._last_seq: Optional[int] = None
        self._last_rx: Optional[float] = None
        # Vérité terrain reçue sur topic_events (Bloc A : factory/line1/events/fault)
        self._event_fault: Optional[str] = None
        self._event_t0: Optional[float] = None
        self._event_ramp_s: float = 0.0

        self._client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                                   client_id=f"cockpit-d-{os.getpid()}")
        self._client.on_connect = self._on_connect
        self._client.on_disconnect = self._on_disconnect
        self._client.on_message = self._on_message
        self._client.reconnect_delay_set(min_delay=1, max_delay=15)

    def start(self) -> None:
        self._client.connect_async(self.host, self.port, keepalive=30)
        self._client.loop_start()

    def stop(self) -> None:
        self._client.loop_stop()
        self._client.disconnect()

    # -- callbacks paho (API v2) ---------------------------------------------- #
    def _on_connect(self, client, userdata, flags, reason_code, properties=None):
        self.connected = not reason_code.is_failure
        if self.connected:
            client.subscribe(self.topic_telemetry, qos=1)
            if self.topic_events:
                client.subscribe(self.topic_events, qos=1)

    def _on_disconnect(self, client, userdata, disconnect_flags, reason_code, properties=None):
        self.connected = False

    def _on_message(self, client, userdata, msg):
        if self.topic_events and msg.topic == self.topic_events:
            self.ingest_event(msg.payload)
            return
        try:
            sample = parse_telemetry_message(msg.payload)
        except (ValueError, KeyError, TypeError):
            self.stats["invalid"] += 1
            return
        self.ingest(sample)

    def ingest_event(self, payload) -> None:
        """Enregistre un événement de changement de panne envoyé par le Bloc A."""
        try:
            text = payload.decode("utf-8") if isinstance(payload, (bytes, bytearray)) else payload
            data = json.loads(text)
            fault = str(data.get("fault", "none"))
            t0 = float(data["sim_time_s"]) if "sim_time_s" in data else None
            ramp = float(data.get("ramp_s", 0.0))
        except (ValueError, TypeError, KeyError):
            return
        with self._lock:
            self._event_fault = fault
            self._event_t0 = t0
            self._event_ramp_s = ramp

    # -- ingestion (testable sans broker) -------------------------------------- #
    def ingest(self, sample: Sample) -> bool:
        with self._lock:
            # Si le simulateur de A redémarre, sim_time_s repart à 1 : on réinitialise le suivi seq.
            if self._last_seq is not None and sample.seq < self._last_seq - 5:
                self._recent.clear()
                self._last_seq = None
            if sample.seq in self._recent:
                self.stats["duplicates"] += 1
                return False
            if self._last_seq is not None and sample.seq > self._last_seq + 1:
                self.stats["lost"] += sample.seq - self._last_seq - 1
            self._recent.append(sample.seq)
            self._last_seq = sample.seq
            self._buf.append(sample)
            self.stats["received"] += 1
            self._last_rx = time.monotonic()
        return True

    def poll(self) -> None:  # rien à faire : paho tourne dans son propre thread
        return None

    def age_s(self) -> Optional[float]:
        return None if self._last_rx is None else time.monotonic() - self._last_rx

    # -- commandes ----------------------------------------------------------- #
    def send(self, command: dict) -> CommandResult:
        if not self.connected:
            return CommandResult(False, "Broker MQTT non connecté : commande non envoyée.",
                                 command, self.topic_control)
        info = self._client.publish(self.topic_control, json.dumps(command), qos=1)
        if info.rc != self._mqtt.MQTT_ERR_SUCCESS:
            return CommandResult(False, f"Échec de publication MQTT (code {info.rc}).",
                                 command, self.topic_control)
        msg = (
            f"Commande publiée sur {self.topic_control}."
            if self.topic_events else
            "Commande publiée. Le format de confirmation (ACK) de A n'est pas encore défini : "
            "vérifie le changement sur les courbes."
        )
        return CommandResult(True, msg, command, self.topic_control)

    def status(self) -> dict:
        last = self.latest()
        with self._lock:
            ev_fault, ev_t0, ev_ramp = self._event_fault, self._event_t0, self._event_ramp_s
        if ev_fault is not None:
            running = ev_fault != "none"
            progress, phase, elapsed = None, None, None
            if running and ev_t0 is not None and last is not None and ev_ramp > 0:
                elapsed = max(0.0, float(last.seq) - ev_t0)
                progress = min(1.0, elapsed / ev_ramp)
                phase = "plateau" if progress >= 1.0 else "dérive en cours"
            elif not running:
                phase = "aucun scénario actif"
            return {
                "scenario_id": ev_fault,
                "running": running,
                "phase": phase,
                "progress": progress,
                "elapsed_s": elapsed,
            }
        normal_id = get_profile(self.profile)["normal_id"]
        sid = last.scenario_id if last else None
        if sid is None and last is not None and self.profile == "bloc_a":
            sid = "none"
        return {
            "scenario_id": sid,
            "running": bool(sid not in (None, "S0", normal_id)),
            "phase": None,
            "progress": None,
            "elapsed_s": None,
        }
