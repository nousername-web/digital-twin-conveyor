
from pathlib import Path
import argparse

import numpy as np
import pandas as pd

from app.config import BASELINES, NOISE_STD, SIGNAL_COLUMNS


# Frozen scenario parameters
SAMPLE_COUNT = 300
SAMPLING_FREQUENCY_HZ = 1
ONSET_DELAY_S = 30
RAMP_S = 180

OUTPUT_DIR = Path("data/synthetic")


def generate_scenario(scenario_id: str, seed: int = 42) -> pd.DataFrame:
    """Generate five minutes of synthetic conveyor telemetry."""

    if scenario_id not in {"S0", "S1", "S2"}:
        raise ValueError("scenario_id must be S0, S1 or S2")

    rng = np.random.default_rng(seed)

    timestamps = pd.date_range(
        start="2026-11-08T10:00:00Z",
        periods=SAMPLE_COUNT,
        freq="1s",
    )

    # Start with normal baseline behavior.
    values = {
        signal: np.full(SAMPLE_COUNT, BASELINES[signal], dtype=float)
        for signal in SIGNAL_COLUMNS
    }

    # Fault progression: zero before onset, then linear ramp to 1.
    time_seconds = np.arange(SAMPLE_COUNT)
    progression = np.clip(
        (time_seconds - ONSET_DELAY_S) / RAMP_S,
        0.0,
        1.0,
    )

    if scenario_id == "S1":
        # Progressive bearing wear.
        targets = {
            "motor_temp": 67.0,
            "vibration_rms": 5.4,
            "motor_current": 4.8,
        }

        for signal, target in targets.items():
            baseline = BASELINES[signal]
            values[signal] = baseline + progression * (target - baseline)

    elif scenario_id == "S2":
        # Temperature sensor drift: measured temperature changes,
        # but the actual motor temperature remains normal.
        baseline = BASELINES["motor_temp"]
        target = 73.0

        values["motor_temp"] = (
            baseline + progression * (target - baseline)
        )

    # Add realistic measurement noise to every signal.
    for signal in SIGNAL_COLUMNS:
        values[signal] += rng.normal(
            loc=0.0,
            scale=NOISE_STD[signal],
            size=SAMPLE_COUNT,
        )

    df = pd.DataFrame(values)
    df.insert(0, "timestamp", timestamps)

    # Keep this label for evaluation only.
    # Preprocessing must remove it before diagnostic/model context.
    df["scenario_id"] = scenario_id

    return df


def main():
    parser = argparse.ArgumentParser(
        description="Generate synthetic Conveyor 2 telemetry."
    )
    parser.add_argument(
        "--scenario",
        choices=["S0", "S1", "S2", "all"],
        default="all",
    )
    args = parser.parse_args()

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    scenarios = ["S0", "S1", "S2"] if args.scenario == "all" else [args.scenario]

    for scenario in scenarios:
        df = generate_scenario(scenario)

        output_file = OUTPUT_DIR / f"{scenario.lower()}_telemetry.csv"
        df.to_csv(output_file, index=False)

        print(f"\nGenerated: {output_file}")
        print(f"Rows: {len(df)}")
        print(df[list(SIGNAL_COLUMNS)].describe().round(3))


if __name__ == "__main__":
    main()
