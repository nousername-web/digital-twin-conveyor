import logging
import json
from pathlib import Path

import pandas as pd

from app.data.preprocessing import preprocess_window
from app.features.engineering import calculate_features
from app.diagnosis.service import diagnose_from_features

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
    force=True,
) 

SCENARIOS = ["S0", "S1", "S2"]


def run_real_diagnosis(scenario: str):
    path = Path("data/synthetic") / f"{scenario.lower()}_telemetry.csv"

    logging.info("\n" + "=" * 65)
    logging.info(f"REAL DIAGNOSTIC TEST — {scenario}")
    logging.info("=" * 65)

    if not path.exists():
        print(f"ERROR: CSV not found: {path}")
        return

    raw_data = pd.read_csv(path)

    # Keep the ground-truth label ONLY for evaluation.
    # It is removed before any diagnostic processing.
    if "scenario_id" in raw_data.columns:
        ground_truth = str(raw_data["scenario_id"].iloc[0])
        raw_data = raw_data.drop(columns=["scenario_id"])
    else:
        ground_truth = scenario

    # 1. Preprocessing (historical CSV replay)
    processed = preprocess_window(
        raw_data,
        check_freshness=False,
    )

    cleaned_data = processed["cleaned"]
    quality = processed["quality"]

    # 2. Feature engineering
    features = calculate_features(
        cleaned_data,
        quality=quality,
    )

    # 3. Real diagnostic: RAG + Ollama/Qwen + JSON validation
    result = diagnose_from_features(
        quality=quality,
        features=features,
    )

    # 4. Display diagnostic
    print("\nDATA QUALITY:")
    print(json.dumps(quality, indent=2, ensure_ascii=False, default=str))

    print("\nDIAGNOSTIC RESULT:")
    print(json.dumps(result, indent=2, ensure_ascii=False, default=str))

    print("\nEVALUATION:")
    print(f"Ground truth (evaluation only): {ground_truth}")
    print(f"Predicted status: {result.get('status')}")
    print(f"Likely cause: {result.get('diagnosis', {}).get('likely_cause')}")
    print(f"Confidence: {result.get('diagnosis', {}).get('confidence')}")

    print("\nREFERENCES:")
    for reference in result.get("references", []):
        print(
            f"- {reference.get('source_title')} "
            f"| {reference.get('source_section')} "
            f"| {reference.get('chunk_id')}"
        )

    return result


if __name__ == "__main__":
    for scenario in SCENARIOS:
        try:
            run_real_diagnosis(scenario)
        except Exception as exc:
            print(f"\nERROR while processing {scenario}: {type(exc).__name__}: {exc}")
