import logging

import numpy as np
import pandas as pd

from app.config import (
    CRITICAL_SIGNALS,
    MAX_AGE_SECONDS,
    MAX_GAP_SECONDS,
    MAX_MISSING_RATIO,
    SAMPLING_INTERVAL_SECONDS,
    SIGNAL_COLUMNS,
    WINDOW_MINUTES,
)

logger = logging.getLogger(__name__)

# Backward-compatible alias for existing imports.
MAX_INTERPOLATION_GAP_SECONDS = MAX_GAP_SECONDS
EXPECTED_SAMPLES = WINDOW_MINUTES * 60 * SAMPLING_INTERVAL_SECONDS


def _format_utc_iso(ts: pd.Timestamp) -> str:
    """Format a timestamp as UTC ISO 8601 with milliseconds."""
    return ts.tz_convert("UTC").strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _to_utc_timestamp(value) -> pd.Timestamp:
    """Normalize a timestamp-like value to UTC."""
    ts = pd.Timestamp(value)
    if ts.tzinfo is None:
        return ts.tz_localize("UTC")
    return ts.tz_convert("UTC")


def _normalize_timestamps(data: pd.DataFrame) -> tuple[pd.DataFrame, int, int]:
    """
    Convert timestamps to UTC, remove invalid timestamps,
    sort chronologically and remove duplicate timestamps.

    Returns (normalized_frame, invalid_timestamp_count, duplicate_count).
    """
    if "timestamp" not in data.columns:
        raise ValueError("Input data must contain a timestamp column.")

    frame = data.copy()

    frame["timestamp"] = pd.to_datetime(
        frame["timestamp"],
        utc=True,
        errors="coerce",
    )

    invalid_timestamp_count = int(frame["timestamp"].isna().sum())
    frame = frame.dropna(subset=["timestamp"])

    frame = frame.sort_values("timestamp", kind="mergesort")

    # Keep the latest received record for duplicate timestamps (e.g. QoS 1 redeliveries).
    duplicate_count = int(frame.duplicated(subset=["timestamp"], keep="last").sum())
    frame = frame.drop_duplicates(subset=["timestamp"], keep="last")

    return frame.reset_index(drop=True), invalid_timestamp_count, duplicate_count


def _longest_missing_run(mask: pd.Series) -> int:
    """Return the longest consecutive sequence of missing samples."""
    if mask.empty:
        return 0

    groups = mask.ne(mask.shift()).cumsum()
    missing_runs = mask[mask].groupby(groups[mask]).size()

    if missing_runs.empty:
        return 0

    return int(missing_runs.max())


def _build_quality_report(
    expected_samples: int,
    raw_stats: dict[str, dict],
    interpolated_count: dict[str, int],
    residual_missing_count: dict[str, int],
    reference_start: pd.Timestamp,
    reference_end: pd.Timestamp,
    latest_data_timestamp: pd.Timestamp,
    now_utc: pd.Timestamp,
    max_age_seconds: int,
    check_freshness: bool,
    invalid_timestamp_count: int,
    duplicate_count: int,
    invalid_value_count: dict[str, int],
) -> dict:
    """
    Build the v1.1 data quality report using raw (pre-interpolation) coverage
    and keeping missing, interpolated, and residual missing counts distinct.
    """
    coverage_percent: dict[str, float] = {}
    missing_count: dict[str, int] = {}
    longest_gap: dict[str, int] = {}
    unavailable_signals: list[str] = []
    warnings: list[str] = []

    if invalid_timestamp_count > 0:
        msg = f"Dropped {invalid_timestamp_count} row(s) with invalid timestamps."
        warnings.append(msg)
        logger.warning(msg)

    if duplicate_count > 0:
        msg = f"Deduplicated {duplicate_count} duplicate timestamp row(s)."
        warnings.append(msg)
        logger.warning(msg)

    min_required_coverage = (1.0 - MAX_MISSING_RATIO) * 100.0

    for signal in SIGNAL_COLUMNS:
        stats = raw_stats[signal]
        raw_missing = stats["missing_count"]
        raw_coverage = stats["coverage_percent"]
        raw_gap = stats["longest_gap"]
        interp = interpolated_count[signal]
        residual = residual_missing_count[signal]
        invalid_vals = invalid_value_count.get(signal, 0)

        coverage_percent[signal] = raw_coverage
        missing_count[signal] = raw_missing
        longest_gap[signal] = raw_gap

        if invalid_vals > 0:
            msg = f"Signal '{signal}': rejected {invalid_vals} non-numeric or non-finite value(s)."
            warnings.append(msg)
            logger.warning(msg)

        reasons: list[str] = []
        if raw_coverage < min_required_coverage:
            reasons.append(f"raw coverage {raw_coverage:.2f}% < {min_required_coverage:.0f}%")
        if raw_gap > MAX_INTERPOLATION_GAP_SECONDS:
            reasons.append(
                f"raw missing gap {raw_gap}s > {MAX_INTERPOLATION_GAP_SECONDS}s (interpolation skipped)"
            )
        if residual > 0:
            reasons.append(f"{residual} residual missing value(s) remain after allowed interpolation")

        if reasons:
            unavailable_signals.append(signal)
            msg = f"Signal '{signal}' marked unavailable: {'; '.join(reasons)}."
            warnings.append(msg)
            logger.warning(msg)
        elif interp > 0:
            msg = f"Signal '{signal}': interpolated {interp} isolated internal missing value(s)."
            warnings.append(msg)
            logger.warning(msg)

    if "motor_current" in unavailable_signals:
        msg = "Signal 'motor_current' unavailable: diagnostic confidence should be reduced."
        warnings.append(msg)
        logger.warning(msg)

    overall_coverage_pct = (
        round(sum(coverage_percent.values()) / len(coverage_percent), 2)
        if coverage_percent
        else 0.0
    )

    # Freshness MUST be computed from latest_data_timestamp, never reference_end.
    data_age_seconds = max(
        0.0,
        (now_utc - latest_data_timestamp).total_seconds(),
    )
    data_is_fresh = (
        data_age_seconds <= max_age_seconds
        if check_freshness
        else None
    )

    if check_freshness and not data_is_fresh:
        msg = (
            f"Stale telemetry: data_age_seconds={data_age_seconds:.2f}s "
            f"exceeds max_age_seconds={max_age_seconds}s."
        )
        warnings.append(msg)
        logger.warning(msg)

    critical_unavailable = [
        signal for signal in CRITICAL_SIGNALS if signal in unavailable_signals
    ]

    sufficient_for_diagnosis = (
        len(critical_unavailable) == 0
        and (data_is_fresh if check_freshness else True)
    )

    return {
        "expected_samples": expected_samples,
        "reference_start": _format_utc_iso(reference_start),
        "reference_end": _format_utc_iso(reference_end),
        "latest_data_timestamp": _format_utc_iso(latest_data_timestamp),
        "coverage_percent": coverage_percent,
        "overall_coverage_pct": overall_coverage_pct,
        "missing_count": missing_count,
        "interpolated_count": interpolated_count,
        "residual_missing_count": residual_missing_count,
        "longest_missing_gap_seconds": longest_gap,
        "invalid_timestamp_count": invalid_timestamp_count,
        "duplicate_count": duplicate_count,
        "invalid_value_count": invalid_value_count,
        "unavailable_signals": unavailable_signals,
        "critical_unavailable_signals": critical_unavailable,
        "freshness_check_enabled": check_freshness,
        "max_age_seconds": max_age_seconds,
        "data_age_seconds": round(data_age_seconds, 2),
        "data_is_fresh": data_is_fresh,
        "warnings": warnings,
        "sufficient_for_diagnosis": sufficient_for_diagnosis,
    }


def preprocess_window(
    data: pd.DataFrame,
    window_minutes: int = WINDOW_MINUTES,
    reference_end=None,
    max_age_seconds: int = MAX_AGE_SECONDS,
    check_freshness: bool = True,
    now_utc=None,
) -> dict:
    """
    Prepare the diagnostic window of conveyor telemetry (v1.1 contract).

    Parameters
    ----------
    data:
        Raw telemetry DataFrame.
    window_minutes:
        Window duration in minutes (default: 5).
    reference_end:
        Optional explicit end of the requested window (UTC).
        In live mode (check_freshness=True) when omitted, defaults to now_utc
        rather than the latest received timestamp.
        In historical replay mode (check_freshness=False) when omitted,
        defaults to latest_data_timestamp.
    max_age_seconds:
        Maximum allowed age (seconds) of latest_data_timestamp relative to now_utc.
    check_freshness:
        If True (live mode), enforce freshness check against latest_data_timestamp.
        If False (historical replay/tests), do not block diagnosis on age.
    now_utc:
        Optional reference current UTC clock (primarily for deterministic tests).

    Returns
    -------
    dict:
        {"cleaned": DataFrame, "quality": dict}
    """
    if data.empty:
        raise ValueError("Input telemetry DataFrame is empty.")

    if window_minutes <= 0:
        raise ValueError("window_minutes must be positive.")

    frame, invalid_timestamp_count, duplicate_count = _normalize_timestamps(data)

    if frame.empty:
        raise ValueError("No valid timestamps were received.")

    # Explicit allow-list: remove scenario_id and every non-approved input field.
    allowed_columns = ["timestamp"] + list(SIGNAL_COLUMNS)

    for signal in SIGNAL_COLUMNS:
        if signal not in frame.columns:
            frame[signal] = np.nan

    frame = frame[allowed_columns].copy()

    # Convert signal values to finite numeric values and count invalid entries.
    invalid_value_count: dict[str, int] = {}
    for signal in SIGNAL_COLUMNS:
        original_present = frame[signal].notna()
        numeric = pd.to_numeric(frame[signal], errors="coerce")
        invalid_mask = ~np.isfinite(numeric)
        invalid_value_count[signal] = int((original_present & invalid_mask).sum())
        numeric.loc[invalid_mask] = np.nan
        frame[signal] = numeric

    # Preserve exact latest observed timestamp before any 1 Hz grid alignment.
    has_any_valid_signal = frame[list(SIGNAL_COLUMNS)].notna().any(axis=1)
    if has_any_valid_signal.any():
        latest_data_timestamp = frame.loc[has_any_valid_signal, "timestamp"].max()
    else:
        latest_data_timestamp = frame["timestamp"].max()

    current_utc = (
        _to_utc_timestamp(now_utc)
        if now_utc is not None
        else pd.Timestamp.now(tz="UTC")
    )

    if reference_end is None:
        if check_freshness:
            # Live mode: window ends at current request time, never latest received sample.
            window_end = latest_data_timestamp.floor("s")
        else:
            # Historical replay/tests: anchor window to the end of the replay data.
            window_end = latest_data_timestamp.floor("s")
    else:
        window_end = _to_utc_timestamp(reference_end)

    # Align sub-second telemetry timestamps onto the 1 Hz grid without dropping rows.
    grid_end = window_end.floor("s")
    if (frame["timestamp"] != frame["timestamp"].dt.floor("s")).any():
        frame["timestamp"] = frame["timestamp"].dt.floor("s")
        frame = frame.sort_values("timestamp", kind="mergesort")
        grid_duplicates = int(frame.duplicated(subset=["timestamp"], keep="last").sum())
        duplicate_count += grid_duplicates
        frame = frame.drop_duplicates(subset=["timestamp"], keep="last").reset_index(drop=True)

    # Expected samples: e.g. 300 samples covering [grid_end - 299s, grid_end].
    expected_samples = int(window_minutes * 60 * SAMPLING_INTERVAL_SECONDS)
    reference_start = grid_end - np.timedelta64(expected_samples - 1, "s")

    expected_timestamps = pd.date_range(
        start=reference_start,
        end=grid_end,
        freq="1s",
        tz="UTC",
    )

    # Keep only observations inside the requested window.
    frame = frame[
        (frame["timestamp"] >= reference_start)
        & (frame["timestamp"] <= grid_end)
    ]

    # Reindex against the complete expected 1 Hz time grid.
    frame = frame.set_index("timestamp").reindex(expected_timestamps)
    frame.index.name = "timestamp"
    frame = frame.reset_index()

    # Compute raw (pre-interpolation) statistics BEFORE touching any missing values.
    raw_stats: dict[str, dict] = {}
    for signal in SIGNAL_COLUMNS:
        raw_missing_mask = frame[signal].isna()
        raw_missing_count = int(raw_missing_mask.sum())
        raw_valid_count = expected_samples - raw_missing_count
        raw_coverage = (
            round(raw_valid_count / expected_samples * 100.0, 2)
            if expected_samples > 0
            else 0.0
        )
        raw_missing_ratio = (
            raw_missing_count / expected_samples
            if expected_samples > 0
            else 1.0
        )
        raw_longest_gap = _longest_missing_run(raw_missing_mask)
        raw_stats[signal] = {
            "missing_count": raw_missing_count,
            "missing_ratio": raw_missing_ratio,
            "coverage_percent": raw_coverage,
            "longest_gap": raw_longest_gap,
        }

    # Track interpolated values separately from raw observations.
    for signal in SIGNAL_COLUMNS:
        frame[f"{signal}_interpolated"] = False

    interpolated_count: dict[str, int] = {}
    residual_missing_count: dict[str, int] = {}

    # Apply the missing-data policy independently to each signal.
    for signal in SIGNAL_COLUMNS:
        raw_missing_mask = frame[signal].isna()
        stats = raw_stats[signal]

        interpolation_allowed = (
            stats["missing_ratio"] <= MAX_MISSING_RATIO
            and stats["longest_gap"] <= MAX_INTERPOLATION_GAP_SECONDS
        )

        if interpolation_allowed and raw_missing_mask.any():
            interpolated = frame[signal].interpolate(
                method="linear",
                limit=MAX_INTERPOLATION_GAP_SECONDS,
                limit_area="inside",
            )
            interpolated_mask = raw_missing_mask & interpolated.notna()
            frame.loc[:, signal] = interpolated
            frame.loc[interpolated_mask, f"{signal}_interpolated"] = True

        interpolated_count[signal] = int(frame[f"{signal}_interpolated"].sum())
        residual_missing_count[signal] = int(frame[signal].isna().sum())

    quality = _build_quality_report(
        expected_samples=expected_samples,
        raw_stats=raw_stats,
        interpolated_count=interpolated_count,
        residual_missing_count=residual_missing_count,
        reference_start=reference_start,
        reference_end=grid_end if reference_end is None else window_end,
        latest_data_timestamp=latest_data_timestamp,
        now_utc=current_utc,
        max_age_seconds=max_age_seconds,
        check_freshness=check_freshness,
        invalid_timestamp_count=invalid_timestamp_count,
        duplicate_count=duplicate_count,
        invalid_value_count=invalid_value_count,
    )

    # scenario_id is never part of this DataFrame.
    cleaned = frame.copy()

    return {
        "cleaned": cleaned,
        "quality": quality,
    }
