from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol


@dataclass(slots=True, frozen=True)
class SourceObservation:
    source: str
    source_event_id: str
    event_type: str
    company_name: str
    company_domain: str | None
    observed_at: datetime
    payload: dict[str, Any] = field(default_factory=dict)
    identifiers: dict[str, str] = field(default_factory=dict)


@dataclass(slots=True, frozen=True)
class FetchResult:
    observations: list[SourceObservation]
    next_cursor: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True, frozen=True)
class SourcePolicy:
    polling_interval_seconds: int
    min_request_interval_seconds: float
    max_attempts: int = 4
    base_backoff_seconds: float = 0.8
    max_backoff_seconds: float = 20.0
    circuit_failure_threshold: int = 3
    circuit_cooldown_seconds: int = 900


class SourceAdapter(Protocol):
    name: str
    policy: SourcePolicy

    async def fetch(self, *, cursor: str | None, limit: int) -> FetchResult: ...
