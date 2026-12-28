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
