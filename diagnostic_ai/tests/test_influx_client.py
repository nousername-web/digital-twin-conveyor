from io import StringIO
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest

from app.config import SIGNAL_COLUMNS
from app.data.influx_client import (
    InfluxConfigError,
    InfluxQueryError,
    build_telemetry_flux_query,
    fetch_recent_telemetry,
    load_influx_csv,
    normalize_influx_dataframe,
)
from app.data.preprocessing import preprocess_window
from app.features.engineering import calculate_features

SAMPLE_ROLE_A_CSV = """#group,false,false,true,true,false,false,true,true,true,true
#datatype,string,long,dateTime:RFC3339,dateTime:RFC3339,dateTime:RFC3339,double,string,string,string,string
#default,_result,,,,,,,,,
,result,table,_start,_stop,_time,_value,_field,_measurement,asset,line
,,0,2026-12-26T18:41:37.596787959Z,2026-12-26T18:46:37.596787959Z,2026-12-26T18:46:37.153669036Z,0.508,belt_speed_m_s,conveyor,conveyor1,line1
,,1,2026-12-26T18:41:37.596787959Z,2026-12-26T18:46:37.596787959Z,2026-12-26T18:46:37.153669036Z,2.164,motor_current_a,conveyor,conveyor1,line1
,,2,2026-12-26T18:41:37.596787959Z,2026-12-26T18:46:37.596787959Z,2026-12-26T18:46:37.153669036Z,68.85,motor_temp_c,conveyor,conveyor1,line1
,,3,2026-12-26T18:41:37.596787959Z,2026-12-26T18:46:37.596787959Z,2026-12-26T18:46:37.153669036Z,119.5,throughput_bpm,conveyor,conveyor1,line1
,,4,2026-12-26T18:41:37.596787959Z,2026-12-26T18:46:37.596787959Z,2026-12-26T18:46:37.153669036Z,1.4,vibration_mm_s,conveyor,conveyor1,line1
"""


def test_build_telemetry_flux_query_targets_role_a_schema():
    query = build_telemetry_flux_query(
        bucket="process",
        measurement="conveyor",
        line_tag="line1",
        asset_tag="conveyor1",
        window_minutes=5,
    )
    assert 'from(bucket: "process")' in query
    assert "range(start: -5m)" in query
    assert 'r._measurement == "conveyor"' in query
    assert 'r.line == "line1" and r.asset == "conveyor1"' in query
    for field in [
        "motor_temp_c",
        "vibration_mm_s",
        "motor_current_a",
        "belt_speed_m_s",
        "throughput_bpm",
    ]:
        assert field in query
    assert "sim_time_s" not in query
    assert "fault_event" not in query


def test_load_influx_csv_maps_role_a_sample_to_canonical_columns():
    df = load_influx_csv(StringIO(SAMPLE_ROLE_A_CSV))
    assert list(df.columns) == ["timestamp"] + list(SIGNAL_COLUMNS)
    assert len(df) == 1
    row = df.iloc[0]
    assert row["belt_speed"] == pytest.approx(0.508)
    assert row["motor_current"] == pytest.approx(2.164)
    assert row["motor_temp"] == pytest.approx(68.85)
    assert row["throughput"] == pytest.approx(119.5)
    assert row["vibration_rms"] == pytest.approx(1.4)
    assert row["timestamp"].tzinfo is not None


def test_normalize_influx_dataframe_pivoted_and_strips_extra_fields():
    raw = pd.DataFrame({
        "result": ["_result", "_result"],
        "table": [0, 0],
        "_time": ["2026-12-26T18:46:36.100Z", "2026-12-26T18:46:37.100Z"],
        "motor_temp_c": [55.0, 55.2],
        "vibration_mm_s": [1.8, 1.85],
        "motor_current_a": [4.5, 4.52],
        "belt_speed_m_s": [0.50, 0.50],
        "throughput_bpm": [120.0, 121.0],
        "sim_time_s": [10.0, 11.0],
        "fault": ["S1", "S1"],
        "asset": ["conveyor1", "conveyor1"],
        "line": ["line1", "line1"],
    })
    df = normalize_influx_dataframe([raw])
    assert list(df.columns) == ["timestamp"] + list(SIGNAL_COLUMNS)
    assert "sim_time_s" not in df.columns
    assert "fault" not in df.columns
    assert len(df) == 2


def test_influx_dataframe_flows_into_preprocessing_and_features():
    timestamps = pd.date_range("2026-12-26T18:40:00.150Z", periods=300, freq="1s")
    raw = pd.DataFrame({
        "_time": timestamps,
        "motor_temp_c": [55.0] * 300,
        "vibration_mm_s": [1.8] * 300,
        "motor_current_a": [4.5] * 300,
        "belt_speed_m_s": [0.50] * 300,
        "throughput_bpm": [120.0] * 300,
        "sim_time_s": list(range(300)),
    })

    canonical = normalize_influx_dataframe(raw)
    processed = preprocess_window(
        canonical,
        check_freshness=True,
        now_utc="2026-12-26T18:44:59.500Z",
    )
    quality = processed["quality"]
    features = calculate_features(processed["cleaned"], quality=quality)

    assert quality["expected_samples"] == 300
    assert quality["overall_coverage_pct"] == 100.0
    assert quality["data_is_fresh"] is True
    assert quality["sufficient_for_diagnosis"] is True
    assert features["motor_temp"]["latest"] == pytest.approx(55.0)
    assert features["vibration_rms"]["mean"] == pytest.approx(1.8)


def test_fetch_recent_telemetry_missing_config_raises():
    with pytest.raises(InfluxConfigError):
        fetch_recent_telemetry(url="", token="t", org="o", bucket="b", measurement="m")


def test_fetch_recent_telemetry_queries_client_and_normalizes():
    pivoted = pd.DataFrame({
        "_time": ["2026-12-26T18:46:37.153669036Z"],
        "motor_temp_c": [68.85],
        "vibration_mm_s": [1.4],
        "motor_current_a": [2.164],
        "belt_speed_m_s": [0.508],
        "throughput_bpm": [119.5],
    })
    mock_client = MagicMock()
    mock_client.__enter__.return_value = mock_client
    mock_client.query_api.return_value.query_data_frame.return_value = pivoted

    with patch("app.data.influx_client.InfluxDBClient", return_value=mock_client):
        df = fetch_recent_telemetry(
            url="http://localhost:8086",
            token="twin-token",
            org="twin",
            bucket="process",
            measurement="conveyor",
        )

    assert len(df) == 1
    assert df.iloc[0]["motor_temp"] == pytest.approx(68.85)
    assert df.iloc[0]["vibration_rms"] == pytest.approx(1.4)


def test_fetch_recent_telemetry_wraps_connection_errors():
    with patch(
        "app.data.influx_client.InfluxDBClient",
        side_effect=ConnectionError("Connection refused"),
    ):
        with pytest.raises(InfluxQueryError):
            fetch_recent_telemetry(
                url="http://localhost:8086",
                token="twin-token",
                org="twin",
                bucket="process",
                measurement="conveyor",
            )
