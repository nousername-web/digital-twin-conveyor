import logging

from collections.abc import Callable
from datetime import datetime, timezone

from app.config import (
    ASSET_ID,
    BASELINES,
    NOISE_STD,
    SIGNAL_COLUMNS,
    SIGNAL_UNITS,
    WINDOW_MINUTES,
)
from app.data.models import DataWindow, DiagnosisResult
from app.diagnosis.llm_client import (
    LlmResponseFormatError,
    LlmUnavailableError,
    generate_diagnostic_json,
)
from app.diagnosis.prompt import (
    build_diagnostic_context,
    build_llm_messages,
    extract_references,
)
from app.rag.client import retrieve_for_features

logger = logging.getLogger(__name__)


# Thresholds are derived from configured sensor noise and baseline values.
# A deviation must exceed both normal noise and a minimum relative variation.
NOISE_MULTIPLIER = 5.0
MIN_RELATIVE_DEVIATION = 0.05
TEMPERATURE_MIN_CHANGE = 5.0


def _build_data_window(quality: dict | None) -> DataWindow | None:
    if not quality:
        return None

    start = quality.get("reference_start")
    end = quality.get("reference_end")

    if not start or not end:
        return None

    return DataWindow(
        start=start,
        end=end,
        duration_minutes=float(WINDOW_MINUTES),
    )


def make_unknown_result(
    quality: dict | None = None,
    reason: str | None = None,
    data_window: DataWindow | None = None,
) -> dict:
    """Build a safe schema-compliant UNKNOWN diagnostic response."""
    quality = quality or {
        "coverage_percent": {},
        "overall_coverage_pct": 0.0,
        "missing_count": {},
        "interpolated_count": {},
        "residual_missing_count": {},
        "unavailable_signals": [],
        "warnings": [],
        "sufficient_for_diagnosis": False,
    }

    explanation = (
        reason
        or "The available data is insufficient for a reliable diagnosis."
    )

    result = DiagnosisResult(
        asset_id=ASSET_ID,
        generated_at=datetime.now(timezone.utc),
        status="UNKNOWN",
        diagnosis={
            "likely_cause": "Insufficient or ambiguous telemetry",
            "explanation": explanation,
            "confidence": "LOW",
        },
        evidence=[],
        recommended_actions=[
            "Verify telemetry availability and sensor data quality before diagnosis."
        ],
        references=[],
        data_window=data_window or _build_data_window(quality),
        data_quality=quality,
    )

    return result.model_dump(mode="json")


def _deviation_threshold(signal: str) -> float:
    """Return a signal-specific threshold based on baseline and sensor noise."""
    baseline = abs(float(BASELINES[signal]))
    noise = abs(float(NOISE_STD[signal]))

    return max(
        NOISE_MULTIPLIER * noise,
        MIN_RELATIVE_DEVIATION * baseline,
    )


def _is_signal_available(features: dict, signal: str) -> bool:
    """Check that a signal has valid, usable features."""
    payload = features.get(signal, {})

    return (
        payload.get("status") in {"AVAILABLE", "PARTIALLY_AVAILABLE"}
        and payload.get("residual_missing_count", 0) == 0
        and payload.get("latest") is not None
        and payload.get("mean") is not None
        and payload.get("first") is not None
    )


def _is_signal_stable(features: dict, signal: str) -> bool:
    """Check whether a signal remains close to its configured baseline."""
    baseline = float(BASELINES[signal])
    threshold = _deviation_threshold(signal)
    latest = float(features[signal]["latest"])

    return abs(latest - baseline) <= threshold


def _build_evidence(signal: str, observation: str, features: dict) -> dict:
    """Build evidence using measured values and configured references."""
    return {
        "signal": signal,
        "observation": observation,
        "latest_value": float(features[signal]["latest"]),
        "unit": SIGNAL_UNITS.get(signal),
        "baseline": float(BASELINES[signal]),
    }

def _is_recommendation_relevant(
    action: str,
    classification: dict,
) -> bool:
    """Reject recommendations unrelated to the deterministic diagnosis."""

    action_lower = action.lower()
    likely_cause = classification.get("likely_cause", "").lower()

    if "bearing" in likely_cause:
        keywords = (
            "bearing",
            "lubrication",
            "vibration",
        )
    elif "temperature sensor" in likely_cause or "sensor drift" in likely_cause:
        keywords = (
            "sensor",
            "temperature",
            "wiring",
            "measurement",
            "calibrat",
        )
    else:
        return False

    return any(keyword in action_lower for keyword in keywords)

def classify_features(features: dict) -> dict:
    """
    Classify telemetry deterministically without using scenario labels.

    Supported signatures:
    - NORMAL: all monitored signals remain close to their baselines.
    - WARNING: vibration and temperature rise together (bearing signature).
    - WARNING: temperature rises while all other signals remain stable
      (possible temperature sensor drift).
    - UNKNOWN: required signals are unavailable or the signature is ambiguous.
    """
    unavailable = [
        signal
        for signal in SIGNAL_COLUMNS
        if not _is_signal_available(features, signal)
    ]

    if unavailable:
        return {
            "status": "UNKNOWN",
            "likely_cause": "Insufficient telemetry for reliable classification",
            "explanation": (
                "The following signals are unavailable or incomplete: "
                + ", ".join(unavailable)
                + "."
            ),
            "confidence": "LOW",
            "evidence": [],
            "recommended_actions": [],
        }

    baseline_temp = float(BASELINES["motor_temp"])
    baseline_vibration = float(BASELINES["vibration_rms"])

    temp_latest = float(features["motor_temp"]["latest"])
    temp_first = float(features["motor_temp"]["first"])
    vibration_latest = float(features["vibration_rms"]["latest"])

    temp_deviation = temp_latest - baseline_temp
    vibration_deviation = vibration_latest - baseline_vibration

    temp_threshold = max(
        _deviation_threshold("motor_temp"),
        TEMPERATURE_MIN_CHANGE,
    )
    vibration_threshold = _deviation_threshold("vibration_rms")

    temperature_elevated = temp_deviation > temp_threshold

    temperature_rising = (
        temperature_elevated
        and temp_latest - temp_first > temp_threshold
    )

    vibration_elevated = vibration_deviation > vibration_threshold

    # Priority 1: bearing signature.
    # Both temperature and vibration must be significantly elevated.
    # Temperature may be rising or already persistently elevated.
    if temperature_elevated and vibration_elevated:
        if temperature_rising:
            temperature_observation = (
                "Motor temperature has increased significantly over "
                "the diagnostic window."
            )
            explanation = (
                "Vibration and motor temperature have both increased "
                "significantly, which is consistent with a possible "
                "bearing deterioration signature."
            )
        else:
            temperature_observation = (
                "Motor temperature remains significantly above its baseline."
            )
            explanation = (
                "Motor temperature and vibration are both significantly "
                "above their baselines. Although temperature did not rise "
                "further during this window, the sustained abnormal pattern "
                "is consistent with possible bearing deterioration."
            )
        return {
            "status": "WARNING",
            "likely_cause": "Possible bearing deterioration",
            "explanation": explanation,
            "confidence": "MEDIUM",
            "evidence": [
                _build_evidence(
                    "vibration_rms",
                    "Vibration is significantly above its baseline.",
                    features,
                ),
                _build_evidence(
                    "motor_temp",
                    temperature_observation,
                    features,
                ),
            ],
            "recommended_actions": [
                "Inspect bearing condition and lubrication during a planned maintenance check."
            ],
        }

    # Priority 2: temperature-only signature.
    other_signals = [
        "vibration_rms",
        "motor_current",
        "belt_speed",
        "throughput",
    ]

    other_signals_stable = all(
        _is_signal_stable(features, signal)
        for signal in other_signals
    )

    if temperature_rising and other_signals_stable:
        return {
            "status": "WARNING",
            "likely_cause": "Possible motor temperature sensor drift",
            "explanation": (
                "Motor temperature has increased significantly while "
                "the other monitored signals remain close to their baselines. "
                "This pattern is consistent with a possible temperature "
                "measurement fault."
            ),
            "confidence": "MEDIUM",
            "evidence": [
                _build_evidence(
                    "motor_temp",
                    "Measured motor temperature has increased significantly while the other monitored signals remain stable.",
                    features,
                ),
            ],
            "recommended_actions": [
                "Verify the motor temperature using an independent calibrated measurement.",
                "Inspect the temperature sensor, wiring, and measurement chain."
            ],
        }

    # NORMAL: all signals must remain within their configured thresholds.
    all_signals_stable = all(
        _is_signal_stable(features, signal)
        for signal in SIGNAL_COLUMNS
    )

    if all_signals_stable:
        return {
            "status": "NORMAL",
            "likely_cause": "No fault detected from available data",
            "explanation": (
                "All monitored signals remain close to their configured "
                "baselines within the diagnostic window."
            ),
            "confidence": "HIGH",
            "evidence": [],
            "recommended_actions": [],
        }

    # A deviation exists, but it does not match a recognized signature.
    return {
        "status": "UNKNOWN",
        "likely_cause": "Unclassified or ambiguous signal deviation",
        "explanation": (
            "One or more signals deviate from their baselines, but the "
            "observed pattern does not match a recognized diagnostic signature."
        ),
        "confidence": "LOW",
        "evidence": [],
        "recommended_actions": [
            "Review the telemetry trends and request a qualified maintenance inspection."
        ],
    }

def _filter_relevant_chunks(
    retrieved_chunks: list[dict],
    classification: dict,
) -> list[dict]:
    """
    Keep RAG documents consistent with the deterministic diagnosis.

    Baseline references are retained for both supported warning signatures.
    If no matching specialist document is found, preserve the original
    retrieval results as a fallback.
    """
    likely_cause = classification.get("likely_cause", "").lower()

    if classification.get("status") != "WARNING":
        return retrieved_chunks

    if "bearing" in likely_cause:
        specialist_keywords = ("bearing",)
    elif "temperature sensor" in likely_cause or "sensor drift" in likely_cause:
        specialist_keywords = ("temperature sensor", "sensor verification")
    else:
        return retrieved_chunks

    relevant_chunks = []
    specialist_found = False

    for chunk in retrieved_chunks:
        title = str(chunk.get("source_title", "")).lower()

        is_baseline = (
            "baseline data" in title
            or "operating reference" in title
        )

        is_specialist = any(
            keyword in title
            for keyword in specialist_keywords
        )

        if is_baseline or is_specialist:
            relevant_chunks.append(chunk)

        if is_specialist:
            specialist_found = True

    if specialist_found:
        return relevant_chunks

    return retrieved_chunks

def _validate_and_ground_llm_payload(
    raw_payload: dict,
    quality: dict,
    retrieved_chunks: list[dict],
    classification: dict,
) -> DiagnosisResult:
    """
    Validate the LLM response while enforcing deterministic classification.

    Status, likely cause, explanation, confidence and evidence are controlled
    by the deterministic classifier. The LLM supplies recommendations only.
    References are always reconstructed from retrieved RAG chunks.
    """
    grounded_refs = [
        ref.model_dump()
        for ref in extract_references(retrieved_chunks)
    ]

    status = classification["status"]

    # Do not allow the LLM to override the deterministic classification.
    if status == "WARNING":
        actions = raw_payload.get("recommended_actions", [])

        if not isinstance(actions, list):
            actions = []

        actions = [
            action.strip()
            for action in actions
            if (
                isinstance(action, str)
                and action.strip()
                and _is_recommendation_relevant(action, classification)
            )
       ]

        # Keep at most two relevant recommendations.
        actions = actions[:2]

        # Fall back to deterministic recommendations if needed.
        if not actions:
            actions = classification["recommended_actions"]

    else:
        actions = classification["recommended_actions"]

    candidate = {
        "asset_id": ASSET_ID,
        "generated_at": datetime.now(timezone.utc),
        "status": status,
        "diagnosis": {
            "likely_cause": classification["likely_cause"],
            "explanation": classification["explanation"],
            "confidence": classification["confidence"],
        },
        "evidence": classification["evidence"],
        "recommended_actions": actions,
        "references": grounded_refs,
        "data_window": _build_data_window(quality),
        "data_quality": quality,
    }

    parsed = DiagnosisResult.model_validate(candidate)

    if parsed.status == "WARNING":
        if not parsed.evidence:
            raise ValueError("status='WARNING' requires at least one evidence item.")
        if not parsed.recommended_actions:
            raise ValueError("status='WARNING' requires at least one recommended action.")

    return parsed


def diagnose_from_features(
    quality: dict,
    features: dict,
    retrieved_chunks: list[dict] | None = None,
    llm_fn: Callable[[list[dict[str, str]]], dict] | None = None,
) -> dict:
    """
    Run the diagnostic engine.

    1. Reject insufficient or stale telemetry.
    2. Classify the signals deterministically.
    3. Retrieve relevant technical knowledge.
    4. Ask the LLM to formulate recommendations.
    5. Enforce the deterministic classification and RAG-grounded references.
    """
    if not quality.get("sufficient_for_diagnosis", False):
        warnings = quality.get("warnings") or []
        reason = (
            "; ".join(warnings)
            if warnings
            else "Telemetry coverage or freshness is insufficient for a reliable diagnosis."
        )
        return make_unknown_result(quality=quality, reason=reason)

    classification = classify_features(features)

    # No LLM call is needed when the data is insufficient or ambiguous.
    if classification["status"] == "UNKNOWN":
        return make_unknown_result(
            quality=quality,
            reason=classification["explanation"],
        )

    # NORMAL diagnostics do not require LLM recommendations or RAG retrieval.
    if classification["status"] == "NORMAL":
        validated = _validate_and_ground_llm_payload(
            raw_payload={},
            quality=quality,
            retrieved_chunks=[],
            classification=classification,
        )
        return validated.model_dump(mode="json")

    rag_warnings: list[str] = []

    if retrieved_chunks is None:
        retrieved_chunks, rag_warnings = retrieve_for_features(
            features,
            quality=quality,
    )

    # Filter retrieved knowledge using the deterministic classification.
    retrieved_chunks = _filter_relevant_chunks(
        retrieved_chunks,
        classification,
)

    effective_quality = dict(quality)

    if rag_warnings:
        effective_quality["warnings"] = (
            list(quality.get("warnings", [])) + rag_warnings
        )

    context = build_diagnostic_context(
        features,
        effective_quality,
        retrieved_chunks,
    )
    messages = build_llm_messages(context)

    def _deterministic_fallback(reason: str) -> dict:
        warning_message = (
            "LLM assistance unavailable; deterministic recommendations used."
        )

        fallback_quality = dict(effective_quality)
        fallback_quality["warnings"] = (
            list(fallback_quality.get("warnings", []))
            + [warning_message]
        )

        logger.warning(
            "LLM fallback activated | asset_id=%s | reason=%s",
            ASSET_ID,
            reason,
        )

        validated = _validate_and_ground_llm_payload(
            raw_payload={},
            quality=fallback_quality,
            retrieved_chunks=retrieved_chunks,
            classification=classification,
        )

        return validated.model_dump(mode="json")

    if llm_fn is not None:
        try:
            raw_payload = llm_fn(messages)

            validated = _validate_and_ground_llm_payload(
                raw_payload,
                quality=effective_quality,
                retrieved_chunks=retrieved_chunks,
                classification=classification,
            )

            return validated.model_dump(mode="json")

        except (LlmUnavailableError, LlmResponseFormatError) as exc:
            return _deterministic_fallback(str(exc))

    validated_box: list[DiagnosisResult] = []

    def _validator(payload: dict) -> None:
        validated_box.clear()

        validated_box.append(
            _validate_and_ground_llm_payload(
                payload,
                quality=effective_quality,
                retrieved_chunks=retrieved_chunks,
                classification=classification,
            )
        )

    try:
        generate_diagnostic_json(
            messages=messages,
            validator_fn=_validator,
        )

        if not validated_box:
            raise LlmResponseFormatError(
                "LLM generation completed without a validated result."
            )

        return validated_box[0].model_dump(mode="json")

    except (LlmUnavailableError, LlmResponseFormatError) as exc:
        return _deterministic_fallback(str(exc))