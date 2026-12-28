"""Client de l'API de diagnostic de C (addendum, section 7) et résultat normalisé.

Règles respectées ici :
* la requête ne contient JAMAIS `scenario_id` (seulement `asset_id` et `window_minutes`) ;
* aucun faux succès : toute erreur devient un `DiagnosticOutcome` avec `ok=False` ;
* le corps des erreurs n'est pas défini dans le contrat (seulement HTTP + code) :
  il est donc lu de façon tolérante (voir `_error_fields`).
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional

import requests
from pydantic import ValidationError

from models import Diagnostic

KIND_OK = "ok"
HTTP_KINDS = {
    400: "invalid_request",
    404: "no_data",
    422: "insufficient_data",
    503: "unavailable",
    500: "internal",
}


@dataclass
class DiagnosticOutcome:
    ok: bool
    kind: str
    diagnostic: Optional[Diagnostic] = None
    http_status: Optional[int] = None
    code: Optional[str] = None
    message: Optional[str] = None
    request_id: Optional[str] = None
    warnings: list = field(default_factory=list)
    duration_ms: Optional[int] = None
    received_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


def build_request_payload(asset_id: str, window_minutes: int) -> dict:
    """Corps de POST /api/v1/diagnostics. Ne contient jamais scenario_id."""
    payload = {"asset_id": asset_id, "window_minutes": int(window_minutes)}
    assert "scenario_id" not in payload
    return payload


def _error_fields(body: Any) -> dict:
    """Extrait code / message / request_id / avertissements d'un corps d'erreur de forme inconnue."""
    layers = []
    if isinstance(body, dict):
        layers.append(body)
        for key in ("error", "detail"):
            if isinstance(body.get(key), dict):
                layers.append(body[key])
    out = {"code": None, "message": None, "request_id": None, "warnings": []}
    for layer in layers:
        out["code"] = out["code"] or layer.get("code") or layer.get("error_code")
        message = layer.get("message")
        if message is None and isinstance(layer.get("detail"), str):
            message = layer["detail"]
        out["message"] = out["message"] or message
        out["request_id"] = out["request_id"] or layer.get("request_id") or layer.get("correlation_id")
        quality = layer.get("data_quality")
        warnings = quality.get("warnings") if isinstance(quality, dict) else layer.get("warnings")
        if isinstance(warnings, list) and not out["warnings"]:
            out["warnings"] = [str(w) for w in warnings]
    return out


def outcome_from_response(status: int, body: Any, asset_id: str,
                          duration_ms: Optional[int] = None) -> DiagnosticOutcome:
    """Transforme (statut HTTP, corps JSON) en résultat normalisé."""
    if status == 200:
        try:
            diagnostic = Diagnostic.model_validate(body)
        except ValidationError as exc:
            details = "; ".join(
                f"{'.'.join(str(p) for p in err['loc'])}: {err['msg']}" for err in exc.errors()[:5]
            )
            return DiagnosticOutcome(False, "bad_response", http_status=200,
                                     message=details, duration_ms=duration_ms)
        if diagnostic.asset_id != asset_id:
            return DiagnosticOutcome(
                False, "bad_response", http_status=200, duration_ms=duration_ms,
                message=f"asset_id reçu {diagnostic.asset_id!r}, attendu {asset_id!r}",
            )
        return DiagnosticOutcome(True, KIND_OK, diagnostic=diagnostic, http_status=200,
                                 duration_ms=duration_ms)

    fields = _error_fields(body)
    return DiagnosticOutcome(
        False,
        HTTP_KINDS.get(status, "unexpected"),
        http_status=status,
        code=fields["code"],
        message=fields["message"],
        request_id=fields["request_id"],
        warnings=fields["warnings"],
        duration_ms=duration_ms,
    )


class RealApiClient:
    """Appelle l'API réelle de C."""

    mode = "real"

    def __init__(self, base_url: str, asset_id: str, window_minutes: int, timeout_s: float,
                 session: Optional[requests.Session] = None):
        self.base_url = base_url.rstrip("/")
        self.asset_id = asset_id
        self.window_minutes = window_minutes
        self.timeout_s = timeout_s
        self._http = session or requests.Session()

    def health(self) -> tuple:
        try:
            response = self._http.get(f"{self.base_url}/api/v1/health", timeout=2.0)
            data = response.json()
            if response.status_code == 200 and isinstance(data, dict) and str(data.get("status", "")).lower() in ("ok", "healthy"):
                return True, f"{data.get('service', 'diagnostic-ai')} v{data.get('version', '1.0')}"
            return False, f"réponse inattendue (HTTP {response.status_code})"
        except (requests.RequestException, ValueError):
            return False, "injoignable"

    def diagnose(self, window_samples=None) -> DiagnosticOutcome:
        """`window_samples` est ignoré : C lit lui-même InfluxDB. Le paramètre existe
        seulement pour garder la même signature que le client simulé."""
        payload = build_request_payload(self.asset_id, self.window_minutes)
        started = time.monotonic()
        try:
            response = self._http.post(f"{self.base_url}/api/v1/diagnostics",
                                       json=payload, timeout=self.timeout_s)
        except requests.Timeout:
            return DiagnosticOutcome(False, "timeout",
                                     duration_ms=int((time.monotonic() - started) * 1000))
        except requests.RequestException as exc:
            return DiagnosticOutcome(False, "network", message=str(exc)[:200],
                                     duration_ms=int((time.monotonic() - started) * 1000))
        duration_ms = int((time.monotonic() - started) * 1000)
        try:
            body = response.json()
        except ValueError:
            body = None
        return outcome_from_response(response.status_code, body, self.asset_id, duration_ms)


def user_message(outcome: DiagnosticOutcome, timeout_s: float) -> str:
    """Message affiché à l'opérateur : ce qui s'est passé et quoi faire."""
    messages = {
        "invalid_request": "La requête de diagnostic est invalide. Vérifie l'équipement et la fenêtre d'analyse.",
        "no_data": "Aucune donnée disponible pour cet équipement. Vérifie que le simulateur publie.",
        "insufficient_data": "Données insuffisantes pour diagnostiquer. Attends davantage de mesures ou vérifie les capteurs.",
        "unavailable": "Service de diagnostic temporairement indisponible (base de données, documentation ou modèle). Réessaie dans un instant.",
        "internal": "Erreur interne du service de diagnostic.",
        "timeout": f"Pas de réponse du service après {timeout_s:.0f} s. Réessaie ; si cela se répète, préviens C.",
        "network": "Service de diagnostic injoignable. Vérifie que l'API de C tourne et que l'adresse est correcte.",
        "bad_response": "La réponse du service ne respecte pas le schéma convenu. Préviens C.",
        "unexpected": f"Réponse inattendue du service (HTTP {outcome.http_status}).",
    }
    return messages.get(outcome.kind, "Erreur inconnue.")
