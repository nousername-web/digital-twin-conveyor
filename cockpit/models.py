"""Schéma du diagnostic renvoyé par l'API de C (addendum, section 6).

D affiche les champs par leur nom : il ne déduit jamais le statut d'un texte libre.
Les champs inconnus sont ignorés, sauf dans `Reference` où ils sont conservés
(ex. un futur `procedure_id`, encore à valider par l'équipe).
"""
from __future__ import annotations

from datetime import datetime
from typing import List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

Status = Literal["NORMAL", "WARNING", "UNKNOWN"]
Confidence = Literal["LOW", "MEDIUM", "HIGH"]


class Diagnosis(BaseModel):
    likely_cause: str
    explanation: str
    confidence: Confidence


class Evidence(BaseModel):
    signal: str
    observation: str
    latest_value: Optional[float] = None
    unit: Optional[str] = None
    baseline: Optional[float] = None


class Reference(BaseModel):
    model_config = ConfigDict(extra="allow")

    source_title: str
    source_section: Optional[str] = None
    page: Optional[int] = None
    chunk_id: str

    @property
    def procedure_id(self) -> Optional[str]:
        value = (self.model_extra or {}).get("procedure_id")
        return str(value) if value else None


class DataWindow(BaseModel):
    start: datetime
    end: datetime


class DataQuality(BaseModel):
    overall_coverage_pct: Optional[float] = None
    warnings: List[str] = Field(default_factory=list)
    sufficient_for_diagnosis: Optional[bool] = None
    data_is_fresh: Optional[bool] = None
    data_age_seconds: Optional[float] = None


class Diagnostic(BaseModel):
    asset_id: str
    generated_at: datetime
    status: Status
    diagnosis: Diagnosis
    evidence: List[Evidence] = Field(default_factory=list)
    recommended_actions: List[str] = Field(default_factory=list)
    references: List[Reference] = Field(default_factory=list)
    data_window: DataWindow
    data_quality: DataQuality
