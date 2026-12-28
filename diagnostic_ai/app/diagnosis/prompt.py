import json
import re
from pathlib import Path

from app.config import (
    ASSET_ID,
    BASELINES,
    NOISE_STD,
    PROMPT_VERSION,
    SIGNAL_COLUMNS,
    SIGNAL_UNITS,
    WINDOW_MINUTES,
)
from app.data.models import ReferenceItem

_PROMPT_PATH = Path(__file__).resolve().parent.parent.parent / "prompts" / "diagnostic_system.txt"

_FORBIDDEN_PROMPT_PATTERN = re.compile(
    r"\b(?:scenario_id|s0|s1|s2|s3|bearing_wear|temp_sensor_drift)\b",
    re.IGNORECASE,
)

_CHUNK_ID_PATTERN = re.compile(r"\bDOC-\d+-s\d+-c\d+\b")


def load_system_prompt() -> str:
    """Load the versioned diagnostic system prompt from prompts/diagnostic_system.txt."""
    return _PROMPT_PATH.read_text(encoding="utf-8").strip()


SYSTEM_PROMPT = load_system_prompt()


def assert_no_ground_truth_in_prompt(text: str) -> None:
    """
    Non-negotiable contract guard (Section 2): verify no scenario_id or
    ground-truth scenario labels appear in any prompt or context sent to the LLM.
    """
    scrubbed = _CHUNK_ID_PATTERN.sub("CHUNK_ID", text)
    match = _FORBIDDEN_PROMPT_PATTERN.search(scrubbed)
    if match:
        raise ValueError(
            f"Ground-truth label '{match.group(0)}' must never reach the LLM context or prompt."
        )


def extract_references(retrieved_chunks: list[dict]) -> list[ReferenceItem]:
    """
    Preserve exact source metadata from Role B's retrieved chunks for final
    diagnostic citations, deduplicated by chunk_id without inventing sources.
    """
    references: list[ReferenceItem] = []
    seen_chunk_ids: set[str] = set()

    for chunk in retrieved_chunks:
        chunk_id = chunk.get("chunk_id")
        if chunk_id is not None and chunk_id in seen_chunk_ids:
            continue
        if chunk_id is not None:
            seen_chunk_ids.add(chunk_id)

        source_title = chunk.get("source_title")
        if not source_title:
            continue

        references.append(
            ReferenceItem(
                source_title=source_title,
                source_section=chunk.get("source_section"),
                page=chunk.get("page"),
                chunk_id=chunk_id,
            )
        )

    return references


def build_diagnostic_context(
    features: dict,
    data_quality: dict,
    retrieved_chunks: list[dict],
) -> dict:
    """
    Build the strict allow-listed diagnostic context for the LLM.
    scenario_id and ground-truth labels are never included.
    """
    allowed_quality_keys = [
        "expected_samples",
        "overall_coverage_pct",
        "coverage_percent",
        "missing_count",
        "interpolated_count",
        "residual_missing_count",
        "unavailable_signals",
        "critical_unavailable_signals",
        "data_age_seconds",
        "data_is_fresh",
        "warnings",
        "sufficient_for_diagnosis",
    ]
    sanitized_quality = {
        k: data_quality[k] for k in allowed_quality_keys if k in data_quality
    }

    context = {
        "prompt_version": PROMPT_VERSION,
        "equipment": {
            "asset_id": ASSET_ID,
            "asset_type": "conveyor_drive",
            "description": "Conveyor 2 drive (electric motor, gearbox, and belt) on a bottling line.",
            "window_minutes": WINDOW_MINUTES,
            "units": SIGNAL_UNITS,
            "baselines": BASELINES,
            "nominal_noise_std": NOISE_STD,
        },
        "data_window": {
            "start": data_quality.get("reference_start"),
            "end": data_quality.get("reference_end"),
        },
        "telemetry_features": {s: features.get(s, {}) for s in SIGNAL_COLUMNS},
        "data_quality": sanitized_quality,
        "retrieved_knowledge": [
            {
                "content": c.get("content", ""),
                "source_title": c.get("source_title"),
                "source_section": c.get("source_section"),
                "page": c.get("page"),
                "chunk_id": c.get("chunk_id"),
                "relevance_score": c.get("relevance_score"),
            }
            for c in retrieved_chunks
        ],
    }

    assert_no_ground_truth_in_prompt(json.dumps(context))
    return context


def build_user_prompt(context: dict) -> str:
    """Format the diagnostic context into a structured user prompt for the LLM."""
    serialized = json.dumps(context, indent=2, ensure_ascii=False)
    assert_no_ground_truth_in_prompt(serialized)
    return (
        "Analyze the following Conveyor 2 Drive diagnostic context and return "
        "ONLY the JSON object matching the required output schema.\n\n"
        f"{serialized}"
    )


def build_llm_messages(context: dict) -> list[dict[str, str]]:
    """Build the system + user message pair with ground-truth isolation enforced."""
    system_text = load_system_prompt()
    user_text = build_user_prompt(context)
    assert_no_ground_truth_in_prompt(system_text)
    assert_no_ground_truth_in_prompt(user_text)
    return [
        {"role": "system", "content": system_text},
        {"role": "user", "content": user_text},
    ]
