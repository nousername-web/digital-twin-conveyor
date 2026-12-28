import sys

from app.config import SIGNAL_COLUMNS
from app.data.influx_client import (
    InfluxConfigError,
    InfluxQueryError,
    fetch_recent_telemetry,
)
from app.data.preprocessing import preprocess_window
from app.features.engineering import calculate_features


def main() -> int:
    try:
        raw_df = fetch_recent_telemetry(window_minutes=5)
    except (InfluxConfigError, InfluxQueryError) as exc:
        print(f"InfluxDB unavailable: {exc}")
        return 1

    print(f"Fetched {len(raw_df)} row(s) from InfluxDB.")
    if raw_df.empty:
        print("No data returned for the last 5 minutes.")
        return 1

    print("\nCANONICAL DATA (head):")
    print(raw_df.head())

    processed = preprocess_window(raw_df, check_freshness=True)
    quality = processed["quality"]
    features = calculate_features(processed["cleaned"], quality=quality)

    print("\nDATA QUALITY:")
    print(quality)

    print("\nFEATURES SUMMARY:")
    for signal in SIGNAL_COLUMNS:
        feat = features[signal]
        print(
            f"  {signal}: status={feat['status']}, "
            f"latest={feat['latest']}, coverage={feat['coverage_percent']}%, "
            f"slope={feat['trend_slope_per_second']}"
        )

    return 0


if __name__ == "__main__":
    sys.exit(main())
