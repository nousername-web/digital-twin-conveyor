"""Client d'API SIMULÉ, pour avancer sans l'API de C.

Ce n'est PAS la logique de C : ce sont de simples règles relatives à la baseline qui
choisissent parmi quelques réponses types (dossier `mocks/`). Le but est de tester
l'affichage : les quatre statuts, les erreurs et le résultat obsolète.

Important : le client reçoit uniquement des MESURES. Il ne reçoit jamais le
`scenario_id`, exactement comme l'API réelle.
"""
from __future__ import annotations

import copy
import json
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from api_client import DiagnosticOutcome, outcome_from_response
from telemetry import BASELINES, SIGNALS, UNITS, get_profile

MOCK_DIR = Path(__file__).parent / "mocks"
MIN_SAMPLES = 60          # moins d'une minute de données : pas de diagnostic
MIN_CRITICAL_COVERAGE = 80.0

FORCED_CHOICES = {
    "none": "Aucune (analyser les mesures)",
    "unknown": "Statut UNKNOWN (HTTP 200)",
    "400": "Erreur 400",
    "404": "Erreur 404",
    "422": "Erreur 422",
    "503": "Erreur 503",
    "500": "Erreur 500",
    "timeout": "Délai dépassé",
}


def _load(*parts: str) -> dict:
    return json.loads(Path(MOCK_DIR, *parts).read_text(encoding="utf-8"))


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z"


def window_stats(samples: list) -> dict:
    """Couverture par signal et moyenne des 10 dernières mesures valides."""
    n = len(samples)
    coverage, tail = {}, {}
    for name in SIGNALS:
        valid = [s.values.get(name) for s in samples if s.values.get(name) is not None]
        coverage[name] = 100.0 * len(valid) / n if n else 0.0
        last = valid[-10:]
        tail[name] = sum(last) / len(last) if last else None
    return {"n": n, "coverage": coverage, "tail": tail}


def relative_changes(tail: dict, baselines: Optional[dict] = None) -> dict:
    bases = baselines or BASELINES
    return {
        name: (None if tail[name] is None else (tail[name] - bases[name]) / bases[name])
        for name in SIGNALS
    }


def classify_window(stats: dict, baselines: Optional[dict] = None) -> str:
    """Règles de test : 'insufficient', 'bearing', 'sensor' ou 'normal'."""
    cov = stats["coverage"]
    if stats["n"] < MIN_SAMPLES or any(cov[s] < MIN_CRITICAL_COVERAGE for s in ("vibration_rms", "motor_temp")):
        return "insufficient"
    rel = relative_changes(stats["tail"], baselines)
    vib, tmp, cur = rel["vibration_rms"], rel["motor_temp"], rel["motor_current"] or 0.0
    if vib > 0.25 and tmp > 0.04:
        return "bearing"
    if tmp > 0.08 and vib < 0.20 and abs(cur) < 0.12:
        return "sensor"
    return "normal"


class MockApiClient:
    mode = "mock"

    def __init__(self, asset_id: str = "conveyor2_drive", latency_s: float = 0.8,
                 profile: str = "standard"):
        self.asset_id = asset_id
        self.latency_s = latency_s
        self.profile = profile
        self._prof = get_profile(profile)
        self.forced: str = "none"  # une clé de FORCED_CHOICES, pilotée depuis la barre latérale

    def health(self) -> tuple:
        return True, "simulé (mock)"

    def diagnose(self, window_samples: Optional[list] = None) -> DiagnosticOutcome:
        time.sleep(self.latency_s)
        samples = window_samples or []

        if self.forced == "timeout":
            return DiagnosticOutcome(False, "timeout", duration_ms=int(self.latency_s * 1000))
        if self.forced in {"400", "404", "422", "503", "500"}:
            body = _load("errors", f"err_{self.forced}.json")
            return outcome_from_response(int(self.forced), body, self.asset_id,
                                         int(self.latency_s * 1000))

        stats = window_stats(samples)
        verdict = "unknown" if self.forced == "unknown" else classify_window(stats, self._prof["baselines"])

        if verdict == "insufficient":
            body = _load("errors", "err_422.json")
            body["data_quality"] = {
                "overall_coverage_pct": round(sum(stats["coverage"].values()) / len(SIGNALS), 1),
                "warnings": [
                    f"{name}: coverage {stats['coverage'][name]:.0f}% (minimum {MIN_CRITICAL_COVERAGE:.0f}%)"
                    for name in ("vibration_rms", "motor_temp")
                    if stats["coverage"][name] < MIN_CRITICAL_COVERAGE
                ] or [f"only {stats['n']} samples in the window (minimum {MIN_SAMPLES})"],
            }
            return outcome_from_response(422, body, self.asset_id, int(self.latency_s * 1000))

        template = {
            "normal": "diag_normal.json",
            "bearing": "diag_s1_bearing.json",
            "sensor": "diag_s2_sensor.json",
            "unknown": "diag_unknown.json",
        }[verdict]
        diag = copy.deepcopy(_load(template))
        diag["asset_id"] = self.asset_id
        if self.profile == "bloc_a" and verdict == "bearing":
            diag["diagnosis"]["likely_cause"] = "Possible shaft misalignment"
            diag["diagnosis"]["explanation"] = (
                "Vibration, motor current and temperature rise progressively while throughput drops."
            )
        elif self.profile == "bloc_a" and verdict == "sensor":
            diag["diagnosis"]["likely_cause"] = "Possible motor overheating"
            diag["diagnosis"]["explanation"] = (
                "Motor temperature increases sharply while vibration and current stay close to baseline."
            )
        self._fill_dynamic_fields(diag, samples, stats, verdict, self._prof)
        return outcome_from_response(200, diag, self.asset_id, int(self.latency_s * 1000))

    @staticmethod
    def _fill_dynamic_fields(diag: dict, samples: list, stats: dict, verdict: str,
                             prof: Optional[dict] = None) -> None:
        bases = prof["baselines"] if prof else BASELINES
        units = prof["units"] if prof else UNITS
        now = datetime.now(timezone.utc)
        diag["generated_at"] = _iso(now)
        if samples:
            end = samples[-1].timestamp
            start = max(samples[0].timestamp, end - timedelta(minutes=5))
            diag["data_window"] = {"start": _iso(start), "end": _iso(end)}
        for item in diag.get("evidence", []):
            signal = item["signal"]
            if signal in SIGNALS:
                value = stats["tail"].get(signal)
                item["latest_value"] = None if value is None else round(value, 2)
                item["baseline"] = bases[signal]
                item["unit"] = units[signal]
        if verdict != "unknown":
            diag["data_quality"]["overall_coverage_pct"] = round(
                sum(stats["coverage"].values()) / len(SIGNALS), 1
            )
            if stats["coverage"]["motor_current"] < MIN_CRITICAL_COVERAGE and verdict != "normal":
                diag["data_quality"]["warnings"].append(
                    "motor_current: low coverage, confidence reduced"
                )
                diag["diagnosis"]["confidence"] = "LOW"
