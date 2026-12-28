import numpy as np
import pandas as pd
import pytest

from app.config import BASELINES, SIGNAL_COLUMNS
from app.data.preprocessing import preprocess_window
from app.features.engineering import calculate_features, calculate_signal_features


def test_baseline_features():
    df = pd.DataFrame({
        s: [BASELINES[s]] * 300
        for s in SIGNAL_COLUMNS
    })

    features = calculate_features(df)

    assert features["motor_temp"]["latest"] == BASELINES["motor_temp"]
    assert features["vibration_rms"]["mean"] == pytest.approx(
        BASELINES["vibration_rms"]
    )
    assert features["motor_temp"]["valid_samples"] == 300
    assert features["motor_temp"]["missing_count"] == 0
    assert features["motor_temp"]["interpolated_count"] == 0
    assert features["motor_temp"]["residual_missing_count"] == 0
    assert features["motor_temp"]["relative_change_pct"] == pytest.approx(0.0)


def test_trend_slope_per_second_and_relative_change_against_baseline():
    timestamps = pd.date_range("2026-11-08T10:00:00Z", periods=300, freq="s")
    t = np.arange(300, dtype=float)
    df = pd.DataFrame({
        "timestamp": timestamps,
        "motor_temp": BASELINES["motor_temp"] + 0.04 * t,
        "vibration_rms": BASELINES["vibration_rms"] + 0.01 * t,
        "motor_current": BASELINES["motor_current"],
        "belt_speed": BASELINES["belt_speed"],
        "throughput": BASELINES["throughput"],
        "scenario_id": ["S1"] * 300,
    })

    features = calculate_features(df)

    assert "scenario_id" not in features
    temp = features["motor_temp"]
    assert temp["trend_slope_per_second"] == pytest.approx(0.04, rel=1e-6)
    expected_rel = (temp["last"] - temp["first"]) / BASELINES["motor_temp"] * 100.0
    assert temp["relative_change_pct"] == pytest.approx(expected_rel, rel=1e-6)
    assert temp["first_timestamp"] == "2026-11-08T10:00:00.000Z"
    assert temp["last_timestamp"] == "2026-11-08T10:04:59.000Z"


def test_relative_change_pct_none_when_baseline_zero():
    df = pd.DataFrame({
        "timestamp": pd.date_range("2026-11-08T10:00:00Z", periods=10, freq="s"),
        "motor_temp": np.linspace(50.0, 60.0, 10),
    })
    feat = calculate_signal_features(df, "motor_temp", baseline=0.0)
    assert feat["relative_change_pct"] is None


def test_interpolated_counts_and_unavailable_signal_exclude_derived_features():
    timestamps = pd.date_range("2026-11-08T10:00:00Z", periods=300, freq="s")
    d = {"timestamp": timestamps}
    for s in SIGNAL_COLUMNS:
        d[s] = [BASELINES[s]] * 300
    df = pd.DataFrame(d)
    df.loc[10:12, "motor_temp"] = None
    df.loc[20:50, "vibration_rms"] = None

    processed = preprocess_window(df, check_freshness=False)
    features = calculate_features(processed["cleaned"], quality=processed["quality"])

    temp = features["motor_temp"]
    assert temp["status"] == "PARTIALLY_AVAILABLE"
    assert temp["valid_samples"] == 297
    assert temp["missing_count"] == 3
    assert temp["interpolated_count"] == 3
    assert temp["residual_missing_count"] == 0
    assert temp["coverage_percent"] == pytest.approx((297 / 300) * 100.0, abs=0.01)
    assert temp["data_age_seconds"] == processed["quality"]["data_age_seconds"]

    vib = features["vibration_rms"]
    assert vib["status"] == "UNAVAILABLE"
    assert vib["missing_count"] == 31
    assert vib["interpolated_count"] == 0
    assert vib["residual_missing_count"] == 31
    assert vib["mean"] is None
    assert vib["trend_slope_per_second"] is None
    assert vib["relative_change_pct"] is None
