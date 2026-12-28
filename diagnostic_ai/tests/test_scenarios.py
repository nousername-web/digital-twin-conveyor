import json
from pathlib import Path

import pandas as pd
import pytest

from app.config import BASELINES, NOISE_STD, SIGNAL_COLUMNS
from app.data.preprocessing import preprocess_window
from app.diagnosis.prompt import build_diagnostic_context
from app.features.engineering import calculate_features

SYNTHETIC_DIR = Path(__file__).resolve().parent.parent / "data" / "synthetic"
FORBIDDEN_LABELS = [
    "scenario_id",
    "bearing_wear",
    "temp_sensor_drift",
    '"S0"',
    '"S1"',
    '"S2"',
]


def _load_scenario(scenario: str) -> pd.DataFrame:
    path = SYNTHETIC_DIR / f"{scenario.lower()}_telemetry.csv"
    assert path.exists(), f"Missing synthetic telemetry file: {path}"
    return pd.read_csv(path)


def _assert_no_ground_truth_leak(cleaned: pd.DataFrame, quality: dict, features: dict) -> None:
    assert "scenario_id" not in cleaned.columns
    assert "scenario_id" not in quality
    assert "scenario_id" not in features

    context = build_diagnostic_context(features, quality, retrieved_chunks=[])
    serialized = json.dumps(context)
    for token in FORBIDDEN_LABELS:
        assert token not in serialized, f"Ground-truth token {token!r} leaked into diagnostic context"


@pytest.mark.parametrize("scenario", ["S0", "S1", "S2"])
def test_scenarios_have_300_samples_and_no_ground_truth_leak(scenario: str):
    raw = _load_scenario(scenario)
    processed = preprocess_window(raw, check_freshness=False)
    cleaned = processed["cleaned"]
    quality = processed["quality"]
    features = calculate_features(cleaned, quality=quality)

    assert quality["expected_samples"] == 300
    assert len(cleaned) == 300
    assert quality["overall_coverage_pct"] == 100.0
    assert quality["data_is_fresh"] is None
    assert quality["freshness_check_enabled"] is False
    assert quality["sufficient_for_diagnosis"] is True
    assert quality["unavailable_signals"] == []
    assert all(features[s]["status"] == "AVAILABLE" for s in SIGNAL_COLUMNS)

    _assert_no_ground_truth_leak(cleaned, quality, features)


def test_scenario_s0_normal_baseline():
    raw = _load_scenario("S0")
    processed = preprocess_window(raw, check_freshness=False)
    features = calculate_features(processed["cleaned"], quality=processed["quality"])

    for signal in SIGNAL_COLUMNS:
        assert features[signal]["mean"] == pytest.approx(
            BASELINES[signal], abs=3 * NOISE_STD[signal]
        )
        assert features[signal]["latest"] == pytest.approx(
            BASELINES[signal], abs=5 * NOISE_STD[signal]
        )
    # Near-zero slopes under normal operation.
    assert abs(features["motor_temp"]["trend_slope_per_second"]) < 0.005
    assert abs(features["vibration_rms"]["trend_slope_per_second"]) < 0.002


def test_scenario_s1_bearing_wear_signal_signature():
    raw = _load_scenario("S1")
    processed = preprocess_window(raw, check_freshness=False)
    features = calculate_features(processed["cleaned"], quality=processed["quality"])

    # Vibration, motor temperature, and motor current all rise progressively.
    assert features["vibration_rms"]["latest"] == pytest.approx(5.4, abs=0.4)
    assert features["vibration_rms"]["trend_slope_per_second"] > 0.01

    assert features["motor_temp"]["latest"] == pytest.approx(67.0, abs=1.5)
    assert features["motor_temp"]["trend_slope_per_second"] > 0.03

    assert features["motor_current"]["latest"] == pytest.approx(4.8, abs=0.35)
    assert features["motor_current"]["trend_slope_per_second"] > 0.0005

    # Belt speed and throughput remain close to baseline.
    assert features["belt_speed"]["mean"] == pytest.approx(
        BASELINES["belt_speed"], abs=3 * NOISE_STD["belt_speed"]
    )
    assert features["throughput"]["mean"] == pytest.approx(
        BASELINES["throughput"], abs=3 * NOISE_STD["throughput"]
    )


def test_scenario_s2_temperature_sensor_drift_signal_signature():
    raw = _load_scenario("S2")
    processed = preprocess_window(raw, check_freshness=False)
    features = calculate_features(processed["cleaned"], quality=processed["quality"])

    # Only measured temperature drifts strongly upward.
    assert features["motor_temp"]["latest"] == pytest.approx(73.0, abs=1.5)
    assert features["motor_temp"]["trend_slope_per_second"] > 0.05

    # Other signals stay near baseline, distinguishing S2 from S1.
    for signal in ["vibration_rms", "motor_current", "belt_speed", "throughput"]:
        assert features[signal]["mean"] == pytest.approx(
            BASELINES[signal], abs=3 * NOISE_STD[signal]
        )
    assert abs(features["vibration_rms"]["trend_slope_per_second"]) < 0.002


def test_scenarios_distinguishable_from_features_without_scenario_id():
    feats = {}
    for scenario in ["S0", "S1", "S2"]:
        processed = preprocess_window(_load_scenario(scenario), check_freshness=False)
        feats[scenario] = calculate_features(processed["cleaned"], quality=processed["quality"])

    # S0 has flat temperature & vibration; S1 rises in both; S2 rises in temperature only.
    assert feats["S0"]["motor_temp"]["trend_slope_per_second"] < 0.005
    assert feats["S1"]["vibration_rms"]["trend_slope_per_second"] > 10 * abs(
        feats["S2"]["vibration_rms"]["trend_slope_per_second"]
    )
    assert feats["S2"]["motor_temp"]["latest"] > feats["S1"]["motor_temp"]["latest"]


@pytest.mark.parametrize("critical_signal", ["motor_temp", "vibration_rms"])
def test_missing_critical_signal_blocks_diagnosis_without_zero_fill(critical_signal: str):
    raw = _load_scenario("S1").copy()
    raw.loc[50:80, critical_signal] = None

    processed = preprocess_window(raw, check_freshness=False)
    cleaned = processed["cleaned"]
    quality = processed["quality"]
    features = calculate_features(cleaned, quality=quality)

    assert critical_signal in quality["unavailable_signals"]
    assert critical_signal in quality["critical_unavailable_signals"]
    assert quality["sufficient_for_diagnosis"] is False
    assert cleaned.loc[50:80, critical_signal].isna().all()
    assert quality["interpolated_count"][critical_signal] == 0
    assert quality["residual_missing_count"][critical_signal] == 31
    assert features[critical_signal]["status"] == "UNAVAILABLE"
    assert features[critical_signal]["trend_slope_per_second"] is None


def test_missing_motor_current_warns_without_blocking_diagnosis():
    raw = _load_scenario("S1").copy()
    raw.loc[50:80, "motor_current"] = None

    processed = preprocess_window(raw, check_freshness=False)
    quality = processed["quality"]
    features = calculate_features(processed["cleaned"], quality=quality)

    assert "motor_current" in quality["unavailable_signals"]
    assert "motor_current" not in quality["critical_unavailable_signals"]
    assert quality["sufficient_for_diagnosis"] is True
    assert any("motor_current" in w and "confidence" in w for w in quality["warnings"])
    assert features["motor_current"]["status"] == "UNAVAILABLE"


def test_historical_csv_flagged_stale_when_live_freshness_enabled():
    raw = _load_scenario("S0")
    processed = preprocess_window(raw, check_freshness=True)
    quality = processed["quality"]

    assert quality["data_is_fresh"] is False
    assert quality["data_age_seconds"] > quality["max_age_seconds"]
    assert quality["sufficient_for_diagnosis"] is False
    assert any("Stale telemetry" in w for w in quality["warnings"])


def test_scenario_small_internal_gap_interpolates_without_inflating_raw_coverage():
    raw = _load_scenario("S1").copy()
    raw.loc[100:103, "vibration_rms"] = None  # 4-second internal gap

    processed = preprocess_window(raw, check_freshness=False)
    quality = processed["quality"]
    features = calculate_features(processed["cleaned"], quality=quality)

    assert quality["missing_count"]["vibration_rms"] == 4
    assert quality["interpolated_count"]["vibration_rms"] == 4
    assert quality["residual_missing_count"]["vibration_rms"] == 0
    assert quality["coverage_percent"]["vibration_rms"] == pytest.approx(
        (296 / 300) * 100.0, abs=0.01
    )
    assert features["vibration_rms"]["coverage_percent"] == pytest.approx(
        (296 / 300) * 100.0, abs=0.01
    )
    assert quality["sufficient_for_diagnosis"] is True
