from app.diagnosis.service import classify_features
import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest
import requests

from app.data.models import DiagnosisResult
from app.data.preprocessing import preprocess_window
from app.diagnosis.llm_client import (
    LlmResponseFormatError,
    LlmUnavailableError,
    check_llm_availability,
    generate_diagnostic_json,
)
from app.diagnosis.prompt import (
    assert_no_ground_truth_in_prompt,
    build_diagnostic_context,
    build_llm_messages,
)
from app.diagnosis.service import diagnose_from_features
from app.features.engineering import calculate_features

SYNTHETIC_DIR = Path(__file__).resolve().parent.parent / "data" / "synthetic"


def _sample_messages() -> list[dict[str, str]]:
    raw = pd.read_csv(SYNTHETIC_DIR / "s1_telemetry.csv")
    processed = preprocess_window(raw, check_freshness=False)
    features = calculate_features(processed["cleaned"], quality=processed["quality"])
    ctx = build_diagnostic_context(features, processed["quality"], retrieved_chunks=[])
    return build_llm_messages(ctx)


@pytest.mark.parametrize(
    "bad_text",
    [
        "scenario_id: S1",
        "The label is S0",
        "Detected S2 drift",
        "Combined S3 fault",
        "Fault: bearing_wear",
        "Fault: temp_sensor_drift",
    ],
)
def test_assert_no_ground_truth_in_prompt_blocks_labels(bad_text: str):
    with pytest.raises(ValueError):
        assert_no_ground_truth_in_prompt(bad_text)


def test_build_llm_messages_contains_no_ground_truth_and_all_sections():
    messages = _sample_messages()
    assert len(messages) == 2
    assert messages[0]["role"] == "system"
    assert messages[1]["role"] == "user"
    assert "conveyor2_drive" in messages[1]["content"]
    assert "telemetry_features" in messages[1]["content"]
    assert "retrieved_knowledge" in messages[1]["content"]
    assert_no_ground_truth_in_prompt(messages[0]["content"])
    assert_no_ground_truth_in_prompt(messages[1]["content"])


def test_check_llm_availability_ollama_found_and_missing():
    mock_resp = MagicMock()
    mock_resp.json.return_value = {"models": [{"name": "qwen2.5:7b-instruct"}]}
    mock_resp.raise_for_status.return_value = None

    with patch("app.diagnosis.llm_client.requests.get", return_value=mock_resp):
        ok = check_llm_availability(provider="ollama", model="qwen2.5:7b-instruct")
        assert ok["available"] is True

        missing = check_llm_availability(provider="ollama", model="other-model")
        assert missing["available"] is False


def test_generate_diagnostic_json_retries_once_on_malformed_json():
    bad_resp = MagicMock()
    bad_resp.raise_for_status.return_value = None
    bad_resp.json.return_value = {"message": {"content": "not valid json"}}

    good_payload = {
        "status": "NORMAL",
        "diagnosis": {
            "likely_cause": "No fault detected from available data",
            "explanation": "All signals stay within nominal noise.",
            "confidence": "HIGH",
        },
        "evidence": [],
        "recommended_actions": [],
        "references": [],
    }
    good_resp = MagicMock()
    good_resp.raise_for_status.return_value = None
    good_resp.json.return_value = {
        "message": {"content": f"```json\n{json.dumps(good_payload)}\n```"}
    }

    with patch("app.diagnosis.llm_client.requests.post", side_effect=[bad_resp, good_resp]) as post_mock:
        parsed = generate_diagnostic_json(
            _sample_messages(),
            provider="ollama",
            model="qwen2.5:7b-instruct",
            max_retries=1,
        )

    assert post_mock.call_count == 2
    assert parsed["status"] == "NORMAL"


def test_generate_diagnostic_json_raises_after_exhausted_retries():
    bad_resp = MagicMock()
    bad_resp.raise_for_status.return_value = None
    bad_resp.json.return_value = {"message": {"content": "{bad json"}}

    with patch("app.diagnosis.llm_client.requests.post", return_value=bad_resp):
        with pytest.raises(LlmResponseFormatError):
            generate_diagnostic_json(
                _sample_messages(),
                provider="ollama",
                model="qwen2.5:7b-instruct",
                max_retries=1,
            )

    with patch(
        "app.diagnosis.llm_client.requests.post",
        side_effect=requests.Timeout("timed out"),
    ):
        with pytest.raises(LlmUnavailableError):
            generate_diagnostic_json(
                _sample_messages(),
                provider="ollama",
                model="qwen2.5:7b-instruct",
                max_retries=1,
            )


def test_diagnose_from_features_skips_llm_when_data_insufficient():
    raw = pd.read_csv(SYNTHETIC_DIR / "s1_telemetry.csv")
    processed = preprocess_window(raw, check_freshness=True)  # stale!
    features = calculate_features(processed["cleaned"], quality=processed["quality"])

    called = False

    def fail_if_called(_messages):
        nonlocal called
        called = True
        return {}

    result = diagnose_from_features(processed["quality"], features, llm_fn=fail_if_called)
    assert called is False
    parsed = DiagnosisResult.model_validate(result)
    assert parsed.status == "UNKNOWN"
    assert parsed.diagnosis["confidence"] == "LOW"


def test_diagnose_from_features_grounds_references_from_rag_only():
    raw = pd.read_csv(SYNTHETIC_DIR / "s1_telemetry.csv")
    processed = preprocess_window(raw, check_freshness=False)
    features = calculate_features(processed["cleaned"], quality=processed["quality"])

    # Simulate LLM attempting to fabricate a nonexistent reference while RAG returned []
    def mock_llm(_messages):
        return {
            "status": "WARNING",
            "diagnosis": {
                "likely_cause": "Possible bearing deterioration",
                "explanation": "Vibration and motor temperature show progressive increases.",
                "confidence": "MEDIUM",
            },
            "evidence": [
                {
                    "signal": "vibration_rms",
                    "observation": "Progressive increase over the diagnostic window",
                    "latest_value": 5.26,
                    "unit": "mm/s RMS",
                    "baseline": 1.8,
                }
            ],
            "recommended_actions": ["Inspect bearing condition"],
            "references": [
                {"source_title": "Fabricated Manual", "chunk_id": "fake-999"}
            ],
        }

    result = diagnose_from_features(
        processed["quality"],
        features,
        retrieved_chunks=[],
        llm_fn=mock_llm,
    )
    parsed = DiagnosisResult.model_validate(result)
    assert parsed.status == "WARNING"
    # Fabricated LLM reference must be stripped when RAG returned [].
    assert parsed.references == []


def test_diagnose_from_features_end_to_end_with_live_rag_and_mock_llm():
    raw = pd.read_csv(SYNTHETIC_DIR / "s1_telemetry.csv")
    processed = preprocess_window(raw, check_freshness=False)
    features = calculate_features(processed["cleaned"], quality=processed["quality"])

    def mock_llm(messages):
        assert_no_ground_truth_in_prompt(messages[1]["content"])
        return {
            "status": "WARNING",
            "diagnosis": {
                "likely_cause": "Possible bearing deterioration",
                "explanation": "vibration_rms and motor_temp rise together while belt_speed and throughput stay at baseline.",
                "confidence": "MEDIUM",
            },
            "evidence": [
                {
                    "signal": "vibration_rms",
                    "observation": "Progressive upward trend across the 5-minute window",
                    "latest_value": features["vibration_rms"]["latest"],
                    "unit": "mm/s RMS",
                    "baseline": 1.8,
                }
            ],
            "recommended_actions": [
                "Inspect bearing condition and lubrication during next planned check."
            ],
        }

    result = diagnose_from_features(processed["quality"], features, llm_fn=mock_llm)
    parsed = DiagnosisResult.model_validate(result)
    assert parsed.status == "WARNING"
    assert len(parsed.references) >= 1
    assert any(ref.chunk_id.startswith("DOC-001") for ref in parsed.references)

@pytest.mark.parametrize(
    ("scenario", "expected_status", "expected_cause"),
    [
        ("s0", "NORMAL", "No fault detected from available data"),
        ("s1", "WARNING", "Possible bearing deterioration"),
        ("s2", "WARNING", "Possible motor temperature sensor drift"),
    ],
)
def test_deterministic_classification(scenario, expected_status, expected_cause):
    raw = pd.read_csv(SYNTHETIC_DIR / f"{scenario}_telemetry.csv")
    processed = preprocess_window(raw, check_freshness=False)
    features = calculate_features(
        processed["cleaned"],
        quality=processed["quality"],
    )

    result = classify_features(features)

    assert result["status"] == expected_status
    assert result["likely_cause"] == expected_cause


def test_s2_classification_overrides_incorrect_llm_normal_result():
    raw = pd.read_csv(SYNTHETIC_DIR / "s2_telemetry.csv")
    processed = preprocess_window(raw, check_freshness=False)
    features = calculate_features(
        processed["cleaned"],
        quality=processed["quality"],
    )

    # Simulate Qwen incorrectly classifying the temperature drift as NORMAL.
    def incorrect_llm(_messages):
        return {
            "status": "NORMAL",
            "diagnosis": {
                "likely_cause": "No fault detected from available data",
                "explanation": "All signals are normal.",
                "confidence": "HIGH",
            },
            "evidence": [],
            "recommended_actions": [],
        }

    result = diagnose_from_features(
        processed["quality"],
        features,
        retrieved_chunks=[],
        llm_fn=incorrect_llm,
    )

    parsed = DiagnosisResult.model_validate(result)

    assert parsed.status == "WARNING"
    assert parsed.diagnosis["likely_cause"] == (
        "Possible motor temperature sensor drift"
    )
    assert parsed.diagnosis["confidence"] == "MEDIUM"
    assert len(parsed.evidence) >= 1
    assert parsed.evidence[0].signal == "motor_temp"
    assert len(parsed.recommended_actions) >= 1


def test_classification_returns_unknown_when_required_signal_unavailable():
    raw = pd.read_csv(SYNTHETIC_DIR / "s2_telemetry.csv")
    processed = preprocess_window(raw, check_freshness=False)
    features = calculate_features(
        processed["cleaned"],
        quality=processed["quality"],
    )

    features["motor_current"]["status"] = "UNAVAILABLE"

    result = classify_features(features)

    assert result["status"] == "UNKNOWN"
    assert result["confidence"] == "LOW"
    assert result["evidence"] == []

def test_diagnose_from_features_skips_llm_for_normal_data():
    raw = pd.read_csv(SYNTHETIC_DIR / "s0_telemetry.csv")
    processed = preprocess_window(raw, check_freshness=False)
    features = calculate_features(
        processed["cleaned"],
        quality=processed["quality"],
    )

    def fail_if_called(_messages):
        raise AssertionError("LLM must not be called for NORMAL diagnostics")

    result = diagnose_from_features(
        processed["quality"],
        features,
        llm_fn=fail_if_called,
    )

    parsed = DiagnosisResult.model_validate(result)

    assert parsed.status == "NORMAL"
    assert parsed.diagnosis["likely_cause"] == (
        "No fault detected from available data"
    )
    assert parsed.evidence == []
    assert parsed.recommended_actions == []
    assert parsed.references == []
