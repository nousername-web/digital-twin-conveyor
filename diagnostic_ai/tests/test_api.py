from unittest.mock import patch

import pandas as pd
from fastapi.testclient import TestClient

from app.config import BASELINES, SIGNAL_COLUMNS
from app.data.influx_client import InfluxQueryError
from app.data.models import DiagnosisResult
from app.diagnosis.llm_client import LlmResponseFormatError, LlmUnavailableError
from app.main import app

client = TestClient(app)


def _fresh_telemetry_df() -> pd.DataFrame:
    end = pd.Timestamp.now(tz="UTC")
    timestamps = pd.date_range(
        end=end,
        periods=300,
        freq="1s",
    )

    data = {"timestamp": timestamps}

    for signal in SIGNAL_COLUMNS:
        data[signal] = [BASELINES[signal]] * 300

    return pd.DataFrame(data)


def test_health_endpoint_matches_contract():
    resp = client.get("/api/v1/health")
    assert resp.status_code == 200
    assert resp.json() == {
        "status": "ok",
        "service": "diagnostic-ai",
        "version": "1.0",
    }


def test_diagnostics_invalid_asset_returns_400():
    resp = client.post("/api/v1/diagnostics", json={"asset_id": "wrong_asset", "window_minutes": 5})
    assert resp.status_code == 400
    assert resp.json()["error_code"] == "INVALID_REQUEST"


def test_diagnostics_invalid_payload_returns_400():
    resp = client.post("/api/v1/diagnostics", json={"asset_id": "conveyor2_drive", "window_minutes": 0})
    assert resp.status_code == 400
    assert resp.json()["error_code"] == "INVALID_REQUEST"


def test_diagnostics_influx_unavailable_returns_503():
    with patch("app.api.routes.fetch_recent_telemetry", side_effect=InfluxQueryError("Influx offline")):
        resp = client.post("/api/v1/diagnostics", json={"asset_id": "conveyor2_drive", "window_minutes": 5})
    assert resp.status_code == 503
    assert resp.json()["error_code"] == "DEPENDENCY_UNAVAILABLE"


def test_diagnostics_empty_data_returns_404():
    empty_df = pd.DataFrame(columns=["timestamp"] + list(SIGNAL_COLUMNS))
    with patch("app.api.routes.fetch_recent_telemetry", return_value=empty_df):
        resp = client.post("/api/v1/diagnostics", json={"asset_id": "conveyor2_drive", "window_minutes": 5})
    assert resp.status_code == 404
    assert resp.json()["error_code"] == "ASSET_NOT_FOUND"


def test_diagnostics_stale_data_returns_422_with_unknown_payload():
    stale_df = _fresh_telemetry_df()
    stale_df["timestamp"] = stale_df["timestamp"] - pd.Timedelta(minutes=15)
    with patch("app.api.routes.fetch_recent_telemetry", return_value=stale_df):
        resp = client.post("/api/v1/diagnostics", json={"asset_id": "conveyor2_drive", "window_minutes": 5})
    assert resp.status_code == 422
    body = resp.json()
    assert body["error_code"] == "INSUFFICIENT_DATA"
    parsed = DiagnosisResult.model_validate(body["diagnostic"])
    assert parsed.status == "UNKNOWN"


def test_diagnostics_llm_unavailable_returns_503():
    df = _fresh_telemetry_df()
    with patch("app.api.routes.fetch_recent_telemetry", return_value=df), patch(
        "app.api.routes.diagnose_from_features",
        side_effect=LlmUnavailableError("LLM timeout"),
    ):
        resp = client.post("/api/v1/diagnostics", json={"asset_id": "conveyor2_drive", "window_minutes": 5})
    assert resp.status_code == 503
    assert resp.json()["error_code"] == "DEPENDENCY_UNAVAILABLE"


def test_diagnostics_llm_malformed_returns_500():
    df = _fresh_telemetry_df()
    with patch("app.api.routes.fetch_recent_telemetry", return_value=df), patch(
        "app.api.routes.diagnose_from_features",
        side_effect=LlmResponseFormatError("bad json"),
    ):
        resp = client.post("/api/v1/diagnostics", json={"asset_id": "conveyor2_drive", "window_minutes": 5})
    assert resp.status_code == 500
    body = resp.json()
    assert body["error_code"] == "DIAGNOSTIC_ERROR"
    assert "request_id" in body


def test_diagnostics_success_returns_200_matching_schema():
    df = _fresh_telemetry_df()
    mock_llm_json = {
        "status": "NORMAL",
        "diagnosis": {
            "likely_cause": "No fault detected from available data",
            "explanation": "All 5 signals remain within normal noise around baselines.",
            "confidence": "HIGH",
        },
        "evidence": [],
        "recommended_actions": [],
        "references": [],
    }
    with patch(
        "app.api.routes.fetch_recent_telemetry",
        return_value=df,
    ):
        with patch(
            "app.diagnosis.llm_client._call_provider",
            return_value='{"status":"NORMAL","diagnosis":{"likely_cause":"No fault detected from available data","explanation":"All signals remain within nominal noise.","confidence":"HIGH"},"evidence":[],"recommended_actions":[],"references":[]}',
        ):
            resp = client.post(
                "/api/v1/diagnostics",
                json={
                    "asset_id": "conveyor2_drive",
                    "window_minutes": 5,
                },
            )
    assert resp.status_code == 200
    parsed = DiagnosisResult.model_validate(resp.json())
    assert parsed.asset_id == "conveyor2_drive"
    assert parsed.status == "NORMAL"
    assert parsed.data_quality.overall_coverage_pct == 100.0
