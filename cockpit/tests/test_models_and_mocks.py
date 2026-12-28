import json
from pathlib import Path

import pytest

from api_client import outcome_from_response
from models import Diagnostic

MOCKS = Path(__file__).parent.parent / "mocks"


@pytest.mark.parametrize("name", ["diag_normal", "diag_s1_bearing", "diag_s2_sensor", "diag_unknown"])
def test_every_diagnostic_mock_matches_the_schema(name):
    data = json.loads((MOCKS / f"{name}.json").read_text(encoding="utf-8"))
    Diagnostic.model_validate(data)


def test_status_is_restricted_to_the_three_v1_values():
    data = json.loads((MOCKS / "diag_normal.json").read_text(encoding="utf-8"))
    data["status"] = "CRITICAL"
    outcome = outcome_from_response(200, data, "conveyor2_drive")
    assert not outcome.ok and outcome.kind == "bad_response"


def test_null_page_and_unknown_reference_fields_are_tolerated():
    data = json.loads((MOCKS / "diag_s1_bearing.json").read_text(encoding="utf-8"))
    data["references"][0]["page"] = None
    data["references"][0]["source_section"] = None
    outcome = outcome_from_response(200, data, "conveyor2_drive")
    assert outcome.ok
    assert outcome.diagnostic.references[0].procedure_id == "PROC-BRG-01"
    assert outcome.diagnostic.references[1].procedure_id is None


def test_wrong_asset_is_rejected():
    data = json.loads((MOCKS / "diag_normal.json").read_text(encoding="utf-8"))
    data["asset_id"] = "other_asset"
    assert outcome_from_response(200, data, "conveyor2_drive").kind == "bad_response"


def test_live_response_from_c_integration_guide():
    """Valide exactement l'exemple de réponse live fourni par C dans API_INTEGRATION.md."""
    c_payload = {
        "asset_id": "conveyor2_drive",
        "generated_at": "2026-12-28T15:01:52.688252Z",
        "status": "WARNING",
        "diagnosis": {
            "likely_cause": "Possible bearing deterioration",
            "explanation": "Motor temperature and vibration are both significantly above their baselines.",
            "confidence": "MEDIUM",
        },
        "evidence": [
            {
                "signal": "vibration_rms",
                "observation": "Vibration is significantly above its baseline.",
                "latest_value": 5.437,
                "unit": "mm/s RMS",
                "baseline": 1.8,
            },
            {
                "signal": "motor_temp",
                "observation": "Motor temperature remains significantly above its baseline.",
                "latest_value": 67.41,
                "unit": "°C",
                "baseline": 55,
            },
        ],
        "recommended_actions": ["Inspect the bearing condition during a planned maintenance check."],
        "references": [
            {
                "source_title": "Bearing Wear Inspection Procedure - Conveyor 2 Drive",
                "source_section": "2. Symptoms and signal signature",
                "page": None,
                "chunk_id": "DOC-001-s2-c1",
            }
        ],
        "data_window": {
            "start": "2026-12-28T14:55:19Z",
            "end": "2026-12-28T15:00:18Z",
            "duration_minutes": 5,
        },
        "data_quality": {
            "coverage_percent": {"motor_temp": 100, "vibration_rms": 100, "motor_current": 100,
                                 "belt_speed": 100, "throughput": 100},
            "overall_coverage_pct": 100,
            "missing_count": {"motor_temp": 0, "vibration_rms": 0, "motor_current": 0,
                              "belt_speed": 0, "throughput": 0},
            "interpolated_count": {"motor_temp": 0, "vibration_rms": 0, "motor_current": 0,
                                   "belt_speed": 0, "throughput": 0},
            "residual_missing_count": {"motor_temp": 0, "vibration_rms": 0, "motor_current": 0,
                                       "belt_speed": 0, "throughput": 0},
            "unavailable_signals": [],
            "data_age_seconds": 0.44,
            "data_is_fresh": True,
            "warnings": [],
            "sufficient_for_diagnosis": True,
        },
    }
    outcome = outcome_from_response(200, c_payload, "conveyor2_drive")
    assert outcome.ok
    assert outcome.diagnostic.status == "WARNING"
    assert outcome.diagnostic.data_quality.sufficient_for_diagnosis is True
    assert outcome.diagnostic.data_quality.data_is_fresh is True
    assert outcome.diagnostic.references[0].page is None
