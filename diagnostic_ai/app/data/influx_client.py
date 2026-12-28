
from io import StringIO
from pathlib import Path
from typing import Any

import pandas as pd
from influxdb_client import InfluxDBClient

from app.config import (
    INFLUX_ASSET_TAG,
    INFLUX_BUCKET,
    INFLUX_FIELD_MAP,
    INFLUX_LINE_TAG,
    INFLUX_MEASUREMENT,
    INFLUX_ORG,
    INFLUX_TOKEN,
    INFLUX_URL,
    MAX_AGE_SECONDS,
    SIGNAL_COLUMNS,
    WINDOW_MINUTES,
)
from app.data.preprocessing import preprocess_window


class InfluxConfigError(ValueError):
    """Raised when required InfluxDB connection settings are missing."""


class InfluxQueryError(RuntimeError):
    """Raised when querying InfluxDB fails."""


# Legacy Role A fields -> canonical application fields.
LEGACY_FIELD_MAP = {
    "motor_temp_c": "motor_temp",
    "vibration_mm_s": "vibration_rms",
    "motor_current_a": "motor_current",
    "belt_speed_m_s": "belt_speed",
    "throughput_bpm": "throughput",
}


def _accepted_field_map() -> dict[str, str]:
    """Return all supported InfluxDB field names mapped to canonical names."""
    mapping = dict(LEGACY_FIELD_MAP)

    for canonical in SIGNAL_COLUMNS:
        mapping[canonical] = canonical

        configured_field = INFLUX_FIELD_MAP.get(canonical)
        if configured_field:
            mapping[configured_field] = canonical

    return mapping


def build_telemetry_flux_query(
    bucket: str = INFLUX_BUCKET,
    measurement: str = INFLUX_MEASUREMENT,
    line_tag: str = INFLUX_LINE_TAG,
    asset_tag: str = INFLUX_ASSET_TAG,
    window_minutes: int = WINDOW_MINUTES,
) -> str:
    """
    Build a Flux query supporting both the current and legacy tag schemas.

    Current schema: asset_id
    Legacy Role A schema: line and asset
    """
    if window_minutes <= 0:
        raise ValueError("window_minutes must be positive.")

    accepted_fields = _accepted_field_map()

    field_filters = " or ".join(
        f'r._field == "{field}"' for field in accepted_fields
    )

    tag_filter = (
        f'((exists r.asset_id) and r.asset_id == "{asset_tag}") '
        f'or '
        f'((exists r.line) and (exists r.asset) '
        f'and r.line == "{line_tag}" and r.asset == "{asset_tag}")'
    )

    return (
        f'from(bucket: "{bucket}")\n'
        f'  |> range(start: -{int(window_minutes)}m)\n'
        f'  |> filter(fn: (r) => r._measurement == "{measurement}")\n'
        f'  |> filter(fn: (r) => {tag_filter})\n'
        f'  |> filter(fn: (r) => {field_filters})\n'
        f'  |> pivot(rowKey: ["_time"], columnKey: ["_field"], valueColumn: "_value")\n'
        f'  |> sort(columns: ["_time"])'
    )


def normalize_influx_dataframe(
    raw: pd.DataFrame | list[pd.DataFrame],
) -> pd.DataFrame:
    """
    Convert pivoted, long-format, or table-list InfluxDB results
    into the canonical DataFrame expected by preprocess_window().
    """
    expected_cols = ["timestamp"] + list(SIGNAL_COLUMNS)

    if isinstance(raw, list):
        non_empty = [
            df for df in raw
            if isinstance(df, pd.DataFrame) and not df.empty
        ]
        if not non_empty:
            return pd.DataFrame(columns=expected_cols)

        frame = pd.concat(non_empty, ignore_index=True)

    elif isinstance(raw, pd.DataFrame):
        if raw.empty:
            return pd.DataFrame(columns=expected_cols)

        frame = raw.copy()

    else:
        raise TypeError(
            "Expected a DataFrame or list of DataFrames from InfluxDB."
        )

    field_map = _accepted_field_map()

    # Handle long/unpivoted InfluxDB format.
    if (
        "_field" in frame.columns
        and "_value" in frame.columns
        and ("_time" in frame.columns or "timestamp" in frame.columns)
    ):
        time_column = "_time" if "_time" in frame.columns else "timestamp"

        frame["_field"] = frame["_field"].map(field_map)
        frame = frame.dropna(subset=["_field"]).copy()

        if frame.empty:
            return pd.DataFrame(columns=expected_cols)

        frame = (
            frame.pivot_table(
                index=time_column,
                columns="_field",
                values="_value",
                aggfunc="last",
            )
            .reset_index()
        )
        frame.columns.name = None

    # Normalize the timestamp column.
    if "_time" in frame.columns and "timestamp" not in frame.columns:
        frame = frame.rename(columns={"_time": "timestamp"})

    if "timestamp" not in frame.columns:
        raise ValueError(
            "InfluxDB result does not contain a '_time' or 'timestamp' column."
        )

    # Normalize signal fields. Prefer canonical fields if both formats exist.
    normalized = pd.DataFrame(index=frame.index)
    normalized["timestamp"] = frame["timestamp"]

    for canonical in SIGNAL_COLUMNS:
        candidates = [
            canonical,
            *[
                source
                for source, target in field_map.items()
                if target == canonical and source != canonical
            ],
        ]

        values = None

        for source in candidates:
            if source not in frame.columns:
                continue

            column = frame[source]

            if isinstance(column, pd.DataFrame):
                column = column.iloc[:, 0]

            if values is None:
                values = column.copy()
            else:
                values = values.combine_first(column)

        normalized[canonical] = (
            values if values is not None else pd.NA
        )

    # Strict allow-list: no metadata, tags, sim_time_s, or ground truth.
    normalized = normalized[expected_cols].copy()

    normalized["timestamp"] = pd.to_datetime(
        normalized["timestamp"],
        utc=True,
        errors="coerce",
    )

    normalized = (
        normalized.dropna(subset=["timestamp"])
        .sort_values("timestamp")
        .reset_index(drop=True)
    )

    for signal in SIGNAL_COLUMNS:
        normalized[signal] = pd.to_numeric(
            normalized[signal],
            errors="coerce",
        )

    return normalized


def load_influx_csv(source: str | Path | StringIO) -> pd.DataFrame:
    """
    Parse an InfluxDB annotated CSV export into canonical telemetry.
    """
    df = pd.read_csv(source, comment="#")
    return normalize_influx_dataframe(df)


def fetch_recent_telemetry(
    window_minutes: int = WINDOW_MINUTES,
    url: str = INFLUX_URL,
    token: str = INFLUX_TOKEN,
    org: str = INFLUX_ORG,
    bucket: str = INFLUX_BUCKET,
    measurement: str = INFLUX_MEASUREMENT,
    line_tag: str = INFLUX_LINE_TAG,
    asset_tag: str = INFLUX_ASSET_TAG,
    timeout_ms: int = 10_000,
) -> pd.DataFrame:
    """
    Fetch recent telemetry and return canonical sensor columns.
    """
    missing = [
        name
        for name, value in [
            ("INFLUX_URL", url),
            ("INFLUX_TOKEN", token),
            ("INFLUX_ORG", org),
            ("INFLUX_BUCKET", bucket),
            ("INFLUX_MEASUREMENT", measurement),
        ]
        if not value
    ]

    if missing:
        raise InfluxConfigError(
            f"Missing required InfluxDB configuration: {', '.join(missing)}"
        )

    flux_query = build_telemetry_flux_query(
        bucket=bucket,
        measurement=measurement,
        line_tag=line_tag,
        asset_tag=asset_tag,
        window_minutes=window_minutes,
    )

    try:
        with InfluxDBClient(
            url=url,
            token=token,
            org=org,
            timeout=timeout_ms,
        ) as client:
            raw: Any = client.query_api().query_data_frame(flux_query)

    except Exception as exc:
        raise InfluxQueryError(
            f"Failed to query InfluxDB: {exc}"
        ) from exc

    return normalize_influx_dataframe(raw)


def fetch_and_preprocess_recent_telemetry(
    window_minutes: int = WINDOW_MINUTES,
    max_age_seconds: int = MAX_AGE_SECONDS,
    check_freshness: bool = True,
    **influx_kwargs,
) -> dict:
    """
    Fetch recent telemetry and run the preprocessing pipeline.
    """
    df = fetch_recent_telemetry(
        window_minutes=window_minutes,
        **influx_kwargs,
    )

    if df.empty:
        raise InfluxQueryError(
            f"No telemetry rows returned from InfluxDB "
            f"for the last {window_minutes} minute(s)."
        )

    return preprocess_window(
        df,
        window_minutes=window_minutes,
        max_age_seconds=max_age_seconds,
        check_freshness=check_freshness,
    )
