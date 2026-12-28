import numpy as np
import pandas as pd

from app.config import BASELINES, SIGNAL_COLUMNS


def _format_utc_iso(ts: pd.Timestamp) -> str:
    """Format a timestamp as UTC ISO 8601 with milliseconds."""
    return ts.tz_convert("UTC").strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _unavailable_feature_payload(
    valid_samples: int,
    raw_missing_count: int,
    interpolated_count: int,
    residual_missing_count: int,
    coverage_percent: float,
    data_age_seconds: float | None,
) -> dict:
    """Build payload for an unavailable signal with derived features excluded."""
    return {
        "status": "UNAVAILABLE",
        "valid_samples": valid_samples,
        "missing_count": raw_missing_count,
        "interpolated_count": interpolated_count,
        "residual_missing_count": residual_missing_count,
        "coverage_percent": round(coverage_percent, 2),
        "data_age_seconds": data_age_seconds,
        "latest": None,
        "mean": None,
        "min": None,
        "max": None,
        "std": None,
        "first": None,
        "last": None,
        "first_timestamp": None,
        "last_timestamp": None,
        "absolute_change": None,
        "relative_change_pct": None,
        "trend_slope_per_second": None,
    }


def calculate_signal_features(
    data: pd.DataFrame,
    signal: str,
    quality: dict | None = None,
    baseline: float | None = None,
) -> dict:
    """
    Calculate statistical and trend features for one signal (v1.1 contract).

    Raw coverage, missing_count, interpolated_count, and residual_missing_count
    are kept strictly distinct. Derived features are excluded when the signal
    is marked unavailable in `quality`.
    """
    data_age_seconds = (
        quality.get("data_age_seconds")
        if quality is not None
        else None
    )

    if signal not in data.columns:
        return _unavailable_feature_payload(
            valid_samples=0,
            raw_missing_count=len(data),
            interpolated_count=0,
            residual_missing_count=len(data),
            coverage_percent=0.0,
            data_age_seconds=data_age_seconds,
        )

    numeric_series = pd.to_numeric(data[signal], errors="coerce").replace(
        [np.inf, -np.inf],
        np.nan,
    )
    total_samples = len(data)
    numeric_valid_mask = numeric_series.notna()

    interp_col = f"{signal}_interpolated"
    if interp_col in data.columns:
        interpolated_mask = data[interp_col].fillna(False).astype(bool) & numeric_valid_mask
        interpolated_count = int(interpolated_mask.sum())
        raw_valid_mask = numeric_valid_mask & ~interpolated_mask
    else:
        interpolated_count = 0
        raw_valid_mask = numeric_valid_mask

    raw_valid_count = int(raw_valid_mask.sum())
    residual_missing_count = int((~numeric_valid_mask).sum())
    raw_missing_count = int((~raw_valid_mask).sum())

    coverage_percent = (
        raw_valid_count / total_samples * 100.0
        if total_samples > 0
        else 0.0
    )

    marked_unavailable = (
        quality is not None
        and signal in quality.get("unavailable_signals", [])
    )

    if marked_unavailable or int(numeric_valid_mask.sum()) == 0:
        return _unavailable_feature_payload(
            valid_samples=raw_valid_count,
            raw_missing_count=raw_missing_count,
            interpolated_count=interpolated_count,
            residual_missing_count=residual_missing_count,
            coverage_percent=coverage_percent,
            data_age_seconds=data_age_seconds,
        )

    valid_data = data.loc[numeric_valid_mask].copy()
    valid_values = numeric_series.loc[numeric_valid_mask].to_numpy(dtype=float)
    valid_count_with_interp = len(valid_values)

    latest = float(valid_values[-1])
    first = float(valid_values[0])

    mean = float(np.mean(valid_values))
    minimum = float(np.min(valid_values))
    maximum = float(np.max(valid_values))

    std = (
        float(np.std(valid_values, ddof=1))
        if valid_count_with_interp > 1
        else 0.0
    )

    absolute_change = latest - first

    signal_baseline = BASELINES.get(signal) if baseline is None else baseline
    relative_change_pct = (
        float((absolute_change / signal_baseline) * 100.0)
        if signal_baseline is not None and signal_baseline != 0
        else None
    )

    first_timestamp = None
    last_timestamp = None
    slope = None

    if "timestamp" in valid_data.columns:
        timestamps = pd.to_datetime(valid_data["timestamp"], utc=True)
        first_timestamp = _format_utc_iso(timestamps.iloc[0])
        last_timestamp = _format_utc_iso(timestamps.iloc[-1])

        if valid_count_with_interp >= 2:
            elapsed_seconds = (
                timestamps - timestamps.iloc[0]
            ).dt.total_seconds().to_numpy(dtype=float)

            if np.ptp(elapsed_seconds) > 0:
                slope = float(
                    np.polyfit(
                        elapsed_seconds,
                        valid_values,
                        1,
                    )[0]
                )

    status = (
        "AVAILABLE"
        if raw_valid_count == total_samples
        else "PARTIALLY_AVAILABLE"
    )

    return {
        "status": status,
        "valid_samples": raw_valid_count,
        "missing_count": raw_missing_count,
        "interpolated_count": interpolated_count,
        "residual_missing_count": residual_missing_count,
        "coverage_percent": round(coverage_percent, 2),
        "data_age_seconds": data_age_seconds,
        "latest": latest,
        "mean": mean,
        "min": minimum,
        "max": maximum,
        "std": std,
        "first": first,
        "last": latest,
        "first_timestamp": first_timestamp,
        "last_timestamp": last_timestamp,
        "absolute_change": float(absolute_change),
        "relative_change_pct": relative_change_pct,
        "trend_slope_per_second": slope,
    }


def calculate_features(
    data: pd.DataFrame,
    quality: dict | None = None,
) -> dict:
    """
    Calculate features for all approved telemetry signals.

    scenario_id and internal preprocessing columns are never
    exposed as diagnostic features.
    """
    features = {}

    for signal in SIGNAL_COLUMNS:
        features[signal] = calculate_signal_features(
            data,
            signal,
            quality=quality,
        )

    return features
