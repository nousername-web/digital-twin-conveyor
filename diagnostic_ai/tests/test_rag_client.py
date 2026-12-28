import sys
from pathlib import Path
from types import ModuleType
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest
import requests

from app.data.preprocessing import preprocess_window
from app.diagnosis.prompt import build_diagnostic_context, extract_references
from app.features.engineering import calculate_features
from app.rag.client import (
    RagNotConfiguredError,
    RagUnavailableError,
    build_rag_query,
    register_retriever,
    retrieve_for_features,
    retrieve_knowledge,
)

SYNTHETIC_DIR = Path(__file__).resolve().parent.parent / "data" / "synthetic"


@pytest.fixture(autouse=True)
def _clear_retriever():
    register_retriever(None)
    yield
    register_retriever(None)


def _sample_chunks() -> list[dict]:
    return [
        {
            "chunk_id": "chunk-001",
            "content": "Inspect bearing housing for abnormal vibration and temperature rise.",
            "source_title": "Bearing Maintenance Guide",
            "source_section": "Condition Monitoring",
            "page": 12,
            "relevance_score": 0.86,
        },
        {
            "chunk_id": "chunk-002",
            "content": "Verify RTD sensor calibration when temperature rises without current or vibration change.",
            "source_title": "Sensor Diagnostics Manual",
            "source_section": "Temperature Drift",
            "page": 7,
            "relevance_score": 0.79,
        },
    ]


@pytest.mark.parametrize(
    "bad_query",
    [
        "Diagnose scenario_id S1",
        "Check S0 baseline",
        "S2 fault procedure",
        "S3 combined fault",
        "Check bearing_wear symptoms",
        "Check temp_sensor_drift procedure",
        "   ",
    ],
)
def test_retrieve_knowledge_rejects_empty_or_ground_truth_queries(bad_query: str):
    register_retriever(lambda q, a, k: [])
    with pytest.raises(ValueError):
        retrieve_knowledge(bad_query)


def test_build_rag_query_from_scenarios_without_leaking_labels():
    for scenario, expected_terms in [
        ("S0", ["normal baseline"]),
        ("S1", ["vibration_rms", "motor_temp"]),
        ("S2", ["motor_temp"]),
    ]:
        raw = pd.read_csv(SYNTHETIC_DIR / f"{scenario.lower()}_telemetry.csv")
        processed = preprocess_window(raw, check_freshness=False)
        features = calculate_features(processed["cleaned"], quality=processed["quality"])

        query = build_rag_query(features, quality=processed["quality"])
        lowered = query.lower()

        for term in expected_terms:
            assert term in lowered
        for forbidden in ["scenario_id", "s0", "s1", "s2", "bearing_wear", "temp_sensor_drift"]:
            assert forbidden not in lowered.split()


def test_retrieve_knowledge_via_registered_python_retriever_preserves_metadata():
    chunks = _sample_chunks()
    captured = {}

    def fake_retriever(query: str, asset_type: str, top_k: int):
        captured["query"] = query
        captured["asset_type"] = asset_type
        captured["top_k"] = top_k
        return {"results": chunks}

    register_retriever(fake_retriever)

    results = retrieve_knowledge("vibration_rms increasing above baseline", top_k=3)
    assert captured["asset_type"] == "conveyor_drive"
    assert captured["top_k"] == 3
    assert len(results) == 2
    assert results[0]["chunk_id"] == "chunk-001"
    assert results[0]["source_title"] == "Bearing Maintenance Guide"
    assert results[0]["source_section"] == "Condition Monitoring"
    assert results[0]["page"] == 12
    assert results[0]["relevance_score"] == pytest.approx(0.86)


def test_retrieve_knowledge_via_http_endpoint():
    mock_resp = MagicMock()
    mock_resp.json.return_value = {"results": _sample_chunks()}
    mock_resp.raise_for_status.return_value = None

    with patch("app.rag.client._load_role_b_retriever", return_value=None), patch(
        "app.rag.client.requests.post", return_value=mock_resp
    ) as post_mock:
        results = retrieve_knowledge(
            "motor_temp increasing",
            endpoint_url="http://localhost:8090/retrieve",
            top_k=3,
        )

    post_mock.assert_called_once()
    assert len(results) == 2
    assert results[1]["chunk_id"] == "chunk-002"


def test_retrieve_knowledge_not_configured_raises():
    with patch("app.rag.client._load_role_b_retriever", return_value=None):
        with pytest.raises(RagNotConfiguredError):
            retrieve_knowledge("motor_temp increasing", endpoint_url="")


def test_retrieve_for_features_handles_empty_and_unavailable_gracefully():
    raw = pd.read_csv(SYNTHETIC_DIR / "s1_telemetry.csv")
    processed = preprocess_window(raw, check_freshness=False)
    features = calculate_features(processed["cleaned"], quality=processed["quality"])

    # Empty RAG result -> [] + warning, never invents sources.
    register_retriever(lambda q, a, k: {"results": []})
    chunks, warnings = retrieve_for_features(features, quality=processed["quality"])
    assert chunks == []
    assert any("no relevant passages" in w.lower() for w in warnings)

    # HTTP failure -> [] + warning when allow_degraded=True, raises when False.
    register_retriever(None)
    with patch("app.rag.client._load_role_b_retriever", return_value=None), patch(
        "app.rag.client.requests.post",
        side_effect=requests.ConnectionError("RAG offline"),
    ), patch("app.rag.client.RAG_ENDPOINT_URL", "http://localhost:8090/retrieve"):
        chunks, warnings = retrieve_for_features(features, allow_degraded=True)
        assert chunks == []
        assert any("unavailable" in w.lower() for w in warnings)

        with pytest.raises(RagUnavailableError):
            retrieve_for_features(features, allow_degraded=False)


def test_retrieved_references_flow_into_context_and_citations():
    raw = pd.read_csv(SYNTHETIC_DIR / "s1_telemetry.csv")
    processed = preprocess_window(raw, check_freshness=False)
    features = calculate_features(processed["cleaned"], quality=processed["quality"])

    register_retriever(lambda q, a, k: {"results": _sample_chunks()})
    chunks, warnings = retrieve_for_features(features, quality=processed["quality"])
    assert warnings == []

    context = build_diagnostic_context(features, processed["quality"], chunks)
    assert len(context["retrieved_knowledge"]) == 2
    assert context["retrieved_knowledge"][0]["chunk_id"] == "chunk-001"
    assert context["retrieved_knowledge"][0]["source_title"] == "Bearing Maintenance Guide"

    refs = extract_references(chunks)
    assert len(refs) == 2
    assert refs[0].chunk_id == "chunk-001"
    assert refs[0].source_title == "Bearing Maintenance Guide"
    assert refs[0].source_section == "Condition Monitoring"
    assert refs[0].page == 12


def test_role_b_python_module_auto_discovery_and_runtime_error_handling():
    fake_rag = ModuleType("rag")
    fake_retrieval = ModuleType("rag.retrieval")
    fake_retrieval.retrieve_knowledge = MagicMock(return_value=_sample_chunks())
    fake_rag.retrieval = fake_retrieval

    with patch.dict(sys.modules, {"rag": fake_rag, "rag.retrieval": fake_retrieval}):
        results = retrieve_knowledge("vibration_rms increasing", top_k=5)
        # top_k is capped at 3 per Role B's contract.
        fake_retrieval.retrieve_knowledge.assert_called_once_with(
            "vibration_rms increasing", "conveyor_drive", 3
        )
        assert len(results) == 2
        assert results[0]["chunk_id"] == "chunk-001"

        # Knowledge base not built (RuntimeError) -> RagUnavailableError.
        fake_retrieval.retrieve_knowledge.side_effect = RuntimeError("chroma_db not built")
        with pytest.raises(RagUnavailableError):
            retrieve_knowledge("vibration_rms increasing")


def test_live_chromadb_retrieval_for_s1_s2_and_off_topic():
    for scenario, expected_doc_prefix in [("S1", "DOC-001"), ("S2", "DOC-002")]:
        raw = pd.read_csv(SYNTHETIC_DIR / f"{scenario.lower()}_telemetry.csv")
        processed = preprocess_window(raw, check_freshness=False)
        features = calculate_features(processed["cleaned"], quality=processed["quality"])

        chunks, warnings = retrieve_for_features(features, quality=processed["quality"])
        assert warnings == []
        assert 1 <= len(chunks) <= 3
        assert any(c["chunk_id"].startswith(expected_doc_prefix) for c in chunks)
        assert all(c["page"] is None and c["relevance_score"] >= 0.25 for c in chunks)

        refs = extract_references(chunks)
        assert len(refs) == len(chunks)

    assert retrieve_knowledge("what is the weather forecast for tomorrow") == []
