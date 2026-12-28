import pandas as pd

from app.config import BASELINES, SIGNAL_COLUMNS
from app.data.models import DataQuality, DiagnosisResult
from app.data.preprocessing import preprocess_window
from app.diagnosis.service import make_unknown_result


def test_unknown_response_matches_schema():
    payload = make_unknown_result()
    parsed = DiagnosisResult.model_validate(payload)
    assert parsed.asset_id == "conveyor2_drive"
    assert parsed.status == "UNKNOWN"
    assert parsed.diagnosis["confidence"] == "LOW"


def test_preprocessing_quality_matches_data_quality_schema():
    timestamps = pd.date_range("2026-01-01T10:00:00Z", periods=300, freq="s")
    df = pd.DataFrame({"timestamp": timestamps, **{s: [BASELINES[s]] * 300 for s in SIGNAL_COLUMNS}})
    quality = preprocess_window(df, check_freshness=False)["quality"]
    parsed = DataQuality.model_validate(quality)
    assert parsed.overall_coverage_pct == 100.0
    assert parsed.residual_missing_count["motor_temp"] == 0
    assert parsed.sufficient_for_diagnosis is True
