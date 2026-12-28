import importlib
import logging
import re
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import requests

from app.config import (
    BASELINES,
    RAG_ENDPOINT_URL,
    RAG_TIMEOUT_SECONDS,
    RAG_TOP_K,
    SIGNAL_COLUMNS,
    SIGNAL_UNITS,
)
from app.data.models import RetrievedChunk

logger = logging.getLogger(__name__)

_FORBIDDEN_QUERY_PATTERN = re.compile(
    r"\b(?:scenario_id|s0|s1|s2|s3|bearing_wear|temp_sensor_drift)\b",
    re.IGNORECASE,
)

_custom_retriever: Callable[[str, str, int], Any] | None = None


class RagUnavailableError(RuntimeError):
    """Raised when Role B's retrieval service is unavailable or fails."""


class RagNotConfiguredError(RagUnavailableError):
    """Raised when neither a Python retriever nor RAG_ENDPOINT_URL is configured."""


def register_retriever(retriever_fn: Callable[[str, str, int], Any] | None) -> None:
    """
    Register Role B's Python retrieval callable `(query, asset_type, top_k) -> results`.
    Pass None to clear the registered callable.
    """
    global _custom_retriever
    _custom_retriever = retriever_fn


def _validate_query(query: str) -> str:
    """Ensure the RAG query is non-empty and free of ground-truth scenario labels."""
    cleaned = query.strip()
    if not cleaned:
        raise ValueError("RAG query must not be empty.")
    if _FORBIDDEN_QUERY_PATTERN.search(cleaned):
        raise ValueError(
            "RAG query must never contain scenario_id or ground-truth scenario labels."
        )
    return cleaned


def _normalize_chunks(raw_response: Any) -> list[dict]:
    """Validate and normalize Role B retrieval output while preserving source metadata."""
    if raw_response is None:
        return []

    if isinstance(raw_response, dict):
        items = raw_response.get("results", [])
    elif isinstance(raw_response, list):
        items = raw_response
    else:
        raise RagUnavailableError(
            f"Unexpected RAG response type: {type(raw_response).__name__}"
        )

    normalized: list[dict] = []
    for item in items:
        chunk = (
            item
            if isinstance(item, RetrievedChunk)
            else RetrievedChunk.model_validate(item)
        )
        normalized.append(chunk.model_dump())

    return normalized


def build_rag_query(features: dict, quality: dict | None = None) -> str:
    """
    Formulate a technical RAG query solely from observed signal features and trends.
    Never uses scenario_id or ground-truth labels.
    """
    elevated: list[str] = []
    stable: list[str] = []

    for signal in SIGNAL_COLUMNS:
        feat = features.get(signal) or {}
        if feat.get("status") == "UNAVAILABLE":
            continue

        latest = feat.get("latest")
        mean = feat.get("mean")
        slope = feat.get("trend_slope_per_second")
        baseline = BASELINES.get(signal)

        if latest is None or baseline is None or baseline == 0:
            continue

        mean_deviation_pct = (
            abs((mean - baseline) / baseline) * 100.0
            if mean is not None
            else 0.0
        )
        trend_change_pct = (
            abs((slope * 300.0) / baseline) * 100.0
            if slope is not None
            else 0.0
        )

        if mean_deviation_pct >= 8.0 or trend_change_pct >= 8.0:
            direction = "increasing" if (slope or 0.0) > 0 else "decreasing"
            elevated.append(f"{signal} {direction}")
        else:
            stable.append(signal)

    if not elevated:
        return (
            "all signals are within the normal baseline envelope for "
            "motor_temp, vibration_rms, motor_current, belt_speed, throughput"
        )

    query = ", ".join(elevated)
    if stable:
        query += " while " + ", ".join(stable) + " stay at baseline"
    return query


def _load_role_b_retriever() -> Callable[[str, str, int], Any] | None:
    """
    Attempt to import Role B's `rag.retrieval.retrieve_knowledge` from the
    project root (or parent workspace if present). Returns None if not installed.
    """
    project_root = Path(__file__).resolve().parent.parent.parent
    if str(project_root) not in sys.path:
        sys.path.insert(0, str(project_root))

    try:
        module = importlib.import_module("rag.retrieval")
    except ImportError:
        return None

    fn = getattr(module, "retrieve_knowledge", None)
    return fn if callable(fn) else None


def retrieve_knowledge(
    query: str,
    asset_type: str = "conveyor_drive",
    top_k: int = RAG_TOP_K,
    endpoint_url: str | None = None,
    timeout_seconds: float = RAG_TIMEOUT_SECONDS,
) -> list[dict]:
    """
    Query Role B's retrieval service using the frozen v1.1 contract.

    Resolution order:
    1. Explicitly registered callable (`register_retriever`)
    2. Role B's Python module (`rag.retrieval.retrieve_knowledge` + ChromaDB)
    3. Role B's HTTP endpoint (`RAG_ENDPOINT_URL` / `endpoint_url`)
    """
    validated_query = _validate_query(query)
    if top_k <= 0:
        raise ValueError("top_k must be positive.")
    capped_top_k = min(top_k, 3)

    retriever_fn = _custom_retriever or _load_role_b_retriever()
    if retriever_fn is not None:
        try:
            raw = retriever_fn(validated_query, asset_type, capped_top_k)
        except ValueError:
            raise
        except Exception as exc:
            raise RagUnavailableError(f"Role B retriever failed: {exc}") from exc
        return _normalize_chunks(raw)

    target_url = RAG_ENDPOINT_URL if endpoint_url is None else endpoint_url
    if not target_url:
        raise RagNotConfiguredError(
            "Role B retrieval is not configured (add rag/ module, set RAG_ENDPOINT_URL, or register_retriever)."
        )

    payload = {
        "query": validated_query,
        "asset_type": asset_type,
        "top_k": capped_top_k,
    }
    try:
        response = requests.post(target_url, json=payload, timeout=timeout_seconds)
        response.raise_for_status()
        raw = response.json()
    except requests.RequestException as exc:
        raise RagUnavailableError(f"RAG endpoint request failed: {exc}") from exc
    except ValueError as exc:
        raise RagUnavailableError(f"Invalid JSON from RAG endpoint: {exc}") from exc

    return _normalize_chunks(raw)


def retrieve_for_features(
    features: dict,
    quality: dict | None = None,
    top_k: int = RAG_TOP_K,
    allow_degraded: bool = True,
) -> tuple[list[dict], list[str]]:
    """
    Orchestrate feature-based RAG retrieval with v1.1 Section 8 error handling.

    Returns `(chunks, warnings)`. When `allow_degraded=True`, an empty result
    or unavailable RAG service returns `([], [warning])` rather than failing
    the entire diagnostic pipeline.
    """
    query = build_rag_query(features, quality=quality)

    # Log the exact query sent to Role B's retrieval service.
    logger.info("RAG_QUERY_SENT: %s", query)

    warnings: list[str] = []

    try:
        chunks = retrieve_knowledge(query=query, asset_type="conveyor_drive", top_k=top_k)
    except RagUnavailableError as exc:
        msg = f"RAG service unavailable: {exc}"
        logger.warning(msg)
        if not allow_degraded:
            raise
        warnings.append(msg)
        return [], warnings

    if not chunks:
        msg = "RAG returned no relevant passages; proceeding without retrieved references."
        logger.warning(msg)
        warnings.append(msg)

    return chunks, warnings
