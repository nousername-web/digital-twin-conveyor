import logging
import time
import uuid

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from app.config import ASSET_ID, WINDOW_MINUTES
from app.data.influx_client import (
    InfluxConfigError,
    InfluxQueryError,
    fetch_recent_telemetry,
)
from app.data.preprocessing import preprocess_window
from app.diagnosis.llm_client import LlmResponseFormatError, LlmUnavailableError
from app.diagnosis.service import diagnose_from_features, make_unknown_result
from app.features.engineering import calculate_features

logger = logging.getLogger(__name__)

router = APIRouter()


class DiagnosticRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    asset_id: str = ASSET_ID
    window_minutes: int = Field(default=WINDOW_MINUTES, ge=1, le=60)


def _error_response(
    status_code: int,
    error_code: str,
    message: str,
    request_id: str,
    extra: dict | None = None,
) -> JSONResponse:
    body: dict = {
        "error_code": error_code,
        "message": message,
        "request_id": request_id,
    }
    if extra:
        body.update(extra)
    return JSONResponse(status_code=status_code, content=body)


@router.get("/health")
def health():
    return {"status": "ok", "service": "diagnostic-ai", "version": "1.0"}


@router.post("/diagnostics")
def diagnostics(request: DiagnosticRequest):
    request_id = str(uuid.uuid4())
    started = time.perf_counter()

    if request.asset_id != ASSET_ID:
        duration_ms = round((time.perf_counter() - started) * 1000.0, 2)
        logger.warning(
            "event=diagnostic_failed request_id=%s asset_id=%s error_code=INVALID_REQUEST duration_ms=%.2f",
            request_id,
            request.asset_id,
            duration_ms,
        )
        return _error_response(
            400,
            "INVALID_REQUEST",
            f"Unsupported asset_id '{request.asset_id}'. Expected '{ASSET_ID}'.",
            request_id,
        )

    try:
        raw_df = fetch_recent_telemetry(window_minutes=request.window_minutes)
    except (InfluxConfigError, InfluxQueryError) as exc:
        duration_ms = round((time.perf_counter() - started) * 1000.0, 2)
        logger.error(
            "event=diagnostic_failed request_id=%s asset_id=%s error_code=DEPENDENCY_UNAVAILABLE duration_ms=%.2f detail=%s",
            request_id,
            request.asset_id,
            duration_ms,
            exc,
        )
        return _error_response(
            503,
            "DEPENDENCY_UNAVAILABLE",
            "Telemetry store (InfluxDB) is currently unavailable.",
            request_id,
        )

    if raw_df.empty:
        duration_ms = round((time.perf_counter() - started) * 1000.0, 2)
        logger.warning(
            "event=diagnostic_failed request_id=%s asset_id=%s error_code=ASSET_NOT_FOUND duration_ms=%.2f",
            request_id,
            request.asset_id,
            duration_ms,
        )
        return _error_response(
            404,
            "ASSET_NOT_FOUND",
            f"No telemetry data found for '{request.asset_id}'.",
            request_id,
        )

    processed = preprocess_window(
        raw_df,
        window_minutes=request.window_minutes,
        check_freshness=True,
    )
    quality = processed["quality"]
    features = calculate_features(processed["cleaned"], quality=quality)

    if not quality.get("sufficient_for_diagnosis", False):
        duration_ms = round((time.perf_counter() - started) * 1000.0, 2)
        reason = "; ".join(quality.get("warnings") or []) or "Insufficient valid telemetry data."
        logger.warning(
            "event=diagnostic_insufficient request_id=%s asset_id=%s error_code=INSUFFICIENT_DATA coverage=%.2f duration_ms=%.2f",
            request_id,
            request.asset_id,
            quality.get("overall_coverage_pct", 0.0),
            duration_ms,
        )
        return _error_response(
            422,
            "INSUFFICIENT_DATA",
            reason,
            request_id,
            extra={"diagnostic": make_unknown_result(quality=quality, reason=reason)},
        )

    try:
        result = diagnose_from_features(quality=quality, features=features)
    except LlmUnavailableError as exc:
        duration_ms = round((time.perf_counter() - started) * 1000.0, 2)
        logger.error(
            "event=diagnostic_failed request_id=%s asset_id=%s error_code=DEPENDENCY_UNAVAILABLE duration_ms=%.2f detail=%s",
            request_id,
            request.asset_id,
            duration_ms,
            exc,
        )
        return _error_response(
            503,
            "DEPENDENCY_UNAVAILABLE",
            "Diagnostic LLM service is currently unavailable.",
            request_id,
        )
    except (LlmResponseFormatError, Exception) as exc:
        duration_ms = round((time.perf_counter() - started) * 1000.0, 2)
        logger.error(
            "event=diagnostic_failed request_id=%s asset_id=%s error_code=DIAGNOSTIC_ERROR duration_ms=%.2f detail=%s",
            request_id,
            request.asset_id,
            duration_ms,
            exc,
        )
        return _error_response(
            500,
            "DIAGNOSTIC_ERROR",
            "Unexpected error during diagnostic generation.",
            request_id,
        )

    duration_ms = round((time.perf_counter() - started) * 1000.0, 2)
    logger.info(
        "event=diagnostic_succeeded request_id=%s asset_id=%s status=%s coverage=%.2f duration_ms=%.2f",
        request_id,
        request.asset_id,
        result.get("status"),
        quality.get("overall_coverage_pct", 0.0),
        duration_ms,
    )
    return result
