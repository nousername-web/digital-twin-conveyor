from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class DataQuality(BaseModel):
    coverage_percent: dict[str, float] = Field(default_factory=dict)
    overall_coverage_pct: float | None = None
    missing_count: dict[str, int] = Field(default_factory=dict)
    interpolated_count: dict[str, int] = Field(default_factory=dict)
    residual_missing_count: dict[str, int] = Field(default_factory=dict)
    unavailable_signals: list[str] = Field(default_factory=list)
    data_age_seconds: float | None = None
    data_is_fresh: bool | None = None
    warnings: list[str] = Field(default_factory=list)
    sufficient_for_diagnosis: bool


class EvidenceItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    signal: str
    observation: str
    latest_value: float | None = None
    unit: str | None = None
    baseline: float | None = None


class ReferenceItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_title: str
    source_section: str | None = None
    page: int | None = None
    chunk_id: str | None = None


class RetrievedChunk(BaseModel):
    chunk_id: str
    content: str
    source_title: str
    source_section: str | None = None
    page: int | None = None
    relevance_score: float | None = None


class DataWindow(BaseModel):
    start: datetime
    end: datetime
    duration_minutes: float | None = None


class DiagnosisResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    asset_id: Literal["conveyor2_drive"] = "conveyor2_drive"
    generated_at: datetime
    status: Literal["NORMAL", "WARNING", "UNKNOWN"]
    diagnosis: dict
    evidence: list[EvidenceItem] = Field(default_factory=list)
    recommended_actions: list[str] = Field(default_factory=list)
    references: list[ReferenceItem] = Field(default_factory=list)
    data_window: DataWindow | None = None
    data_quality: DataQuality

    @field_validator("diagnosis")
    @classmethod
    def _validate_diagnosis_fields(cls, value: dict) -> dict:
        required = {"likely_cause", "explanation", "confidence"}
        keys = set(value.keys())
        if keys != required:
            raise ValueError(
                f"diagnosis must contain exactly {sorted(required)}, got {sorted(keys)}"
            )
        if not isinstance(value["likely_cause"], str) or not value["likely_cause"].strip():
            raise ValueError("diagnosis.likely_cause must be a non-empty string")
        if not isinstance(value["explanation"], str) or not value["explanation"].strip():
            raise ValueError("diagnosis.explanation must be a non-empty string")
        if value["confidence"] not in {"LOW", "MEDIUM", "HIGH"}:
            raise ValueError("diagnosis.confidence must be LOW, MEDIUM, or HIGH")
        return value
