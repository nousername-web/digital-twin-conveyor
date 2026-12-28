
import pandas as pd

from app.data.preprocessing import preprocess_window
from app.features.engineering import calculate_features


def run_pipeline(scenario: str):

    path = f"data/synthetic/{scenario.lower()}_telemetry.csv"

    # 1. Load raw telemetry.
    raw_data = pd.read_csv(path)

    print(f"\n{'=' * 55}")
    print(f"SCENARIO: {scenario}")
    print(f"{'=' * 55}")

    print("\nRAW DATA:")
    print(raw_data.head())

    # 2. Preprocess the five-minute window (historical CSV replay).
    processed = preprocess_window(raw_data, check_freshness=False)

    cleaned_data = processed["cleaned"]
    quality = processed["quality"]

    print("\nDATA QUALITY:")
    print(quality)

    # 3. Calculate features.
    features = calculate_features(cleaned_data, quality=quality)

    print("\nCALCULATED FEATURES:")

    for signal, values in features.items():
        print(f"\n{signal}")

        for feature, value in values.items():
            print(f"  {feature}: {value}")

    # 4. Verify that the evaluation label is excluded.
    assert "scenario_id" not in cleaned_data.columns

    return features, quality


if __name__ == "__main__":

    for scenario in ["S0", "S1", "S2"]:
        run_pipeline(scenario)
