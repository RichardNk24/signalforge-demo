from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

from app.services.normalization import normalize_domain


class CompanyHint(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    domain: str | None = Field(default=None, max_length=255)
    identifiers: dict[str, str] = Field(default_factory=dict)

    @field_validator("domain")
    @classmethod
    def normalize_company_domain(cls, value: str | None) -> str | None:
        return normalize_domain(value)


class ObservationCreate(BaseModel):
    source: str = Field(min_length=1, max_length=100)
    event_type: str = Field(min_length=1, max_length=100)
    company: CompanyHint
    observed_at: datetime
    payload: dict[str, Any]

    @field_validator("source", "event_type")
    @classmethod
    def normalize_identifier(cls, value: str) -> str:
        return value.strip().lower()

    @field_validator("observed_at")
    @classmethod
    def require_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            raise ValueError("observed_at must include a timezone")
        return value.astimezone(timezone.utc)


class ObservationAccepted(BaseModel):
    observation_id: UUID
    stream_id: str
    status: str = "accepted"


class SignalOut(BaseModel):
    id: UUID
    company_id: UUID
    company_name: str
    company_domain: str | None
    event_type: str
    fingerprint: str
    payload: dict[str, Any]
    evidence_count: int
    first_observed_at: datetime
    created_at: datetime


class ResolutionDecisionOut(BaseModel):
    observation_id: UUID
    company_id: UUID | None
    company_name: str | None
    outcome: str
    failure_reason: str | None = None
    confidence: float
    algorithm_version: str
    candidate_count: int
    explanation: dict[str, Any]
    created_at: datetime


class SourceRunOut(BaseModel):
    id: UUID
    source: str
    status: str
    fetched_count: int
    enqueued_count: int
    skipped_count: int
    error_count: int
    requests_attempted: int = 0
    requests_succeeded: int = 0
    requests_failed: int = 0
    retry_count: int = 0
    rate_limit_count: int = 0
    latency_ms: int = 0
    details: dict[str, Any]
    started_at: datetime
    finished_at: datetime | None


class CompanyIntelligenceOut(BaseModel):
    company_id: UUID
    company_name: str
    company_domain: str | None
    momentum_score: float
    confidence: float
    engineering_score: float
    hiring_score: float
    market_score: float
    corporate_score: float
    first_party_score: float
    risk_score: float
    source_count: int
    evidence_count: int
    summary: str
    dimensions: dict[str, Any]
    evidence: list[dict[str, Any]]
    calculated_at: datetime


class DerivedSignalOut(BaseModel):
    id: UUID
    company_id: UUID
    company_name: str
    company_domain: str | None
    signal_type: str
    score: float
    confidence: float
    direction: str
    headline: str
    summary: str
    source_count: int
    evidence_count: int
    metrics: dict[str, Any]
    evidence: list[dict[str, Any]]
    first_observed_at: datetime
    updated_at: datetime
