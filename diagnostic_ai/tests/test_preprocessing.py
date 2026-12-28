import numpy as np
import pandas as pd
import pytest

from app.config import BASELINES, SIGNAL_COLUMNS
from app.data.preprocessing import preprocess_window


def sample_data(n=300, start="2026-01-01T10:00:00Z"):
    timestamps = pd.date_range(start, periods=n, freq="s")
    d = {"timestamp": timestamps}
    for s in SIGNAL_COLUMNS:
        d[s] = [BASELINES[s]] * n
    d["scenario_id"] = ["S0"] * n
    return pd.DataFrame(d)


def test_preprocess_excludes_scenario_id_and_keeps_300_samples():
    result = preprocess_window(sample_data(), check_freshness=False)
    assert "scenario_id" not in result["cleaned"].columns
    assert "scenario_id" not in result["quality"]
    assert len(result["cleaned"]) == 300
    assert result["quality"]["sufficient_for_diagnosis"] is True
    assert result["quality"]["freshness_check_enabled"] is False
    assert result["quality"]["data_is_fresh"] is None
    assert result["quality"]["overall_coverage_pct"] == 100.0


def test_large_missing_gap_marks_signal_unavailable_not_zero():
    d = sample_data()
    d.loc[10:40, "vibration_rms"] = None
    result = preprocess_window(d, check_freshness=False)
    quality = result["quality"]
    cleaned = result["cleaned"]

    assert "vibration_rms" in quality["unavailable_signals"]
    assert "vibration_rms" in quality["critical_unavailable_signals"]
    assert quality["sufficient_for_diagnosis"] is False
    # Gap must stay NaN (never filled with 0 and never interpolated),
    # while raw non-missing observations remain intact.
    assert cleaned.loc[10:40, "vibration_rms"].isna().all()
    assert cleaned.loc[0:9, "vibration_rms"].notna().all()
    assert cleaned.loc[41:299, "vibration_rms"].notna().all()
    assert quality["missing_count"]["vibration_rms"] == 31
    assert quality["interpolated_count"]["vibration_rms"] == 0
    assert quality["residual_missing_count"]["vibration_rms"] == 31
    assert quality["coverage_percent"]["vibration_rms"] == pytest.approx(
        (269 / 300) * 100.0, abs=0.01
    )


def test_small_internal_gap_keeps_raw_coverage_distinct_from_interpolated():
    d = sample_data()
    d.loc[10:12, "motor_temp"] = None  # 3-second isolated internal gap
    result = preprocess_window(d, check_freshness=False)
    quality = result["quality"]
    cleaned = result["cleaned"]

    assert "motor_temp" not in quality["unavailable_signals"]
    assert quality["missing_count"]["motor_temp"] == 3
    assert quality["interpolated_count"]["motor_temp"] == 3
    assert quality["residual_missing_count"]["motor_temp"] == 0
    # Raw coverage must exclude interpolated values.
    assert quality["coverage_percent"]["motor_temp"] == pytest.approx(
        (297 / 300) * 100.0, abs=0.01
    )
    assert cleaned.loc[10:12, "motor_temp_interpolated"].all()
    assert cleaned.loc[10:12, "motor_temp"].notna().all()
    assert quality["sufficient_for_diagnosis"] is True


def test_edge_missing_value_not_interpolated_and_marks_unavailable():
    d = sample_data()
    d.loc[0, "motor_temp"] = None
    result = preprocess_window(d, check_freshness=False)
    quality = result["quality"]
    cleaned = result["cleaned"]

    assert pd.isna(cleaned.loc[0, "motor_temp"])
    assert quality["missing_count"]["motor_temp"] == 1
    assert quality["interpolated_count"]["motor_temp"] == 0
    assert quality["residual_missing_count"]["motor_temp"] == 1
    assert "motor_temp" in quality["unavailable_signals"]
    assert quality["sufficient_for_diagnosis"] is False


def test_live_mode_uses_latest_data_as_reference_end_and_detects_stale_data():
    d = sample_data(start="2026-11-08T10:00:00Z")
    # Latest observation is 2026-11-08T10:04:59Z; request arrives 300s later.
    now = "2026-11-08T10:09:59Z"
    result = preprocess_window(
        d,
        max_age_seconds=120,
        check_freshness=True,
        now_utc=now,
    )
    quality = result["quality"]

    assert quality["reference_end"] == "2026-11-08T10:04:59.000Z"
    assert quality["latest_data_timestamp"] == "2026-11-08T10:04:59.000Z"
    assert quality["data_age_seconds"] == pytest.approx(300.0, abs=0.01)
    assert quality["data_is_fresh"] is False
    assert quality["sufficient_for_diagnosis"] is False
    assert any("Stale telemetry" in w for w in quality["warnings"])


def test_freshness_uses_latest_data_timestamp_not_reference_end():
    d = sample_data(start="2026-11-08T10:00:00Z")
    # Explicitly pass reference_end close to now while data itself is 200s old.
    result = preprocess_window(
        d,
        reference_end="2026-11-08T10:08:19Z",
        max_age_seconds=120,
        check_freshness=True,
        now_utc="2026-11-08T10:08:19Z",
    )
    quality = result["quality"]

    assert quality["reference_end"] == "2026-11-08T10:08:19.000Z"
    assert quality["latest_data_timestamp"] == "2026-11-08T10:04:59.000Z"
    assert quality["data_age_seconds"] == pytest.approx(200.0, abs=0.01)
    assert quality["data_is_fresh"] is False
    assert quality["sufficient_for_diagnosis"] is False


def test_live_mode_fresh_data_with_subsecond_clock_succeeds():
    d = sample_data(start="2026-11-08T10:00:00Z")
    result = preprocess_window(
        d,
        max_age_seconds=120,
        check_freshness=True,
        now_utc="2026-11-08T10:04:59.650Z",
    )
    quality = result["quality"]

    assert quality["reference_end"] == "2026-11-08T10:04:59.000Z"
    assert quality["latest_data_timestamp"] == "2026-11-08T10:04:59.000Z"
    assert quality["data_age_seconds"] == pytest.approx(0.65, abs=0.01)
    assert quality["data_is_fresh"] is True
    assert quality["coverage_percent"]["motor_temp"] == 100.0
    assert quality["sufficient_for_diagnosis"] is True


def test_duplicates_out_of_order_and_invalid_entries_are_logged_and_handled():
    d = sample_data()
    # Shuffle rows and inject a duplicate, an invalid timestamp, and a bad numeric value.
    dup_row = d.iloc[[50]].copy()
    dup_row["motor_temp"] = 60.0
    bad_ts_row = d.iloc[[0]].copy()
    bad_ts_row["timestamp"] = "not-a-timestamp"
    d = pd.concat([d.iloc[::-1], dup_row, bad_ts_row], ignore_index=True)
    d["belt_speed"] = d["belt_speed"].astype(object)
    d.loc[d["timestamp"] == pd.Timestamp("2026-01-01T10:00:20Z"), "belt_speed"] = "invalid"
    d.loc[d["timestamp"] == pd.Timestamp("2026-01-01T10:00:21Z"), "throughput"] = np.inf

    result = preprocess_window(d, check_freshness=False)
    quality = result["quality"]
    cleaned = result["cleaned"]

    assert cleaned["timestamp"].is_monotonic_increasing
    assert quality["duplicate_count"] == 1
    assert quality["invalid_timestamp_count"] == 1
    assert quality["invalid_value_count"]["belt_speed"] == 1
    assert quality["invalid_value_count"]["throughput"] == 1
    assert cleaned.loc[50, "motor_temp"] == 60.0
    assert quality["interpolated_count"]["belt_speed"] == 1
    assert quality["interpolated_count"]["throughput"] == 1
    assert quality["coverage_percent"]["belt_speed"] == pytest.approx(
        (299 / 300) * 100.0, abs=0.01
    )


def test_missing_motor_current_warns_without_blocking_critical_signals():
    d = sample_data()
    d.loc[10:40, "motor_current"] = None
    result = preprocess_window(d, check_freshness=False)
    quality = result["quality"]

    assert "motor_current" in quality["unavailable_signals"]
    assert "motor_current" not in quality["critical_unavailable_signals"]
    assert quality["sufficient_for_diagnosis"] is True
    assert any("motor_current" in w and "confidence" in w for w in quality["warnings"])
def test_historical_mode_does_not_claim_data_is_fresh():
    result = preprocess_window(
        sample_data(),
        check_freshness=False,
    )

    quality = result["quality"]

    assert quality["freshness_check_enabled"] is False
    assert quality["data_is_fresh"] is None
    assert quality["sufficient_for_diagnosis"] is True
