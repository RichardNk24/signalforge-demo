from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from rapidfuzz.fuzz import ratio, token_set_ratio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.signal import CanonicalSignal
from app.services.normalization import normalize_text

DEDUP_ALGORITHM_VERSION = "event-dedup-v2.0"
AUTO_DEDUP_THRESHOLD = 0.86
CANDIDATE_WINDOW = timedelta(days=45)


@dataclass(slots=True, frozen=True)
class EventMatch:
    signal: CanonicalSignal
    score: float
    semantic_similarity: float
    actor_similarity: float
    role_similarity: float
    temporal_similarity: float


def _value(payload: dict[str, Any], *keys: str) -> str:
    for key in keys:
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return normalize_text(value)
    return ""


def _event_text(payload: dict[str, Any]) -> str:
    preferred = [
        _value(payload, "person", "name", "executive"),
        _value(payload, "role", "title", "position"),
        _value(payload, "previous_company", "previous_employer", "from_company"),
        _value(payload, "headline", "summary", "text"),
    ]
    if any(preferred):
        return " | ".join(value for value in preferred if value)
    return normalize_text(json.dumps(payload, sort_keys=True, ensure_ascii=False))


def _time_similarity(left: datetime, right: datetime) -> float:
    delta_hours = abs((left - right).total_seconds()) / 3600.0
    if delta_hours <= 24:
        return 1.0
    if delta_hours <= 72:
        return 0.85
    if delta_hours <= 24 * 7:
        return 0.60
    if delta_hours <= 24 * 30:
        return 0.30
    return 0.0


def score_event(
    *,
    incoming_payload: dict[str, Any],
    incoming_observed_at: datetime,
    candidate: CanonicalSignal,
) -> EventMatch:
    candidate_payload = json.loads(candidate.payload_json)
    semantic_similarity = token_set_ratio(
        _event_text(incoming_payload), _event_text(candidate_payload)
    ) / 100.0
    actor_similarity = ratio(
        _value(incoming_payload, "person", "name", "executive"),
        _value(candidate_payload, "person", "name", "executive"),
    ) / 100.0
    role_similarity = token_set_ratio(
        _value(incoming_payload, "role", "title", "position"),
        _value(candidate_payload, "role", "title", "position"),
    ) / 100.0
    temporal_similarity = _time_similarity(incoming_observed_at, candidate.first_observed_at)

    # Actor identity is intentionally weighted heavily for executive/talent events.
    score = (
        0.38 * semantic_similarity
        + 0.32 * actor_similarity
        + 0.18 * role_similarity
        + 0.12 * temporal_similarity
    )
    return EventMatch(
        signal=candidate,
        score=score,
        semantic_similarity=semantic_similarity,
        actor_similarity=actor_similarity,
        role_similarity=role_similarity,
        temporal_similarity=temporal_similarity,
    )


async def find_duplicate_signal(
    session: AsyncSession,
    *,
    company_id: uuid.UUID,
    event_type: str,
    payload: dict[str, Any],
    observed_at: datetime,
) -> EventMatch | None:
    lower_bound = observed_at - CANDIDATE_WINDOW
    upper_bound = observed_at + CANDIDATE_WINDOW
    candidates = (
        await session.execute(
            select(CanonicalSignal).where(
                CanonicalSignal.company_id == company_id,
                CanonicalSignal.event_type == event_type,
                CanonicalSignal.first_observed_at >= lower_bound,
                CanonicalSignal.first_observed_at <= upper_bound,
            )
        )
    ).scalars().all()

    if not candidates:
        return None
    best = max(
        (
            score_event(
                incoming_payload=payload,
                incoming_observed_at=observed_at,
                candidate=candidate,
            )
            for candidate in candidates
        ),
        key=lambda match: match.score,
    )
    return best if best.score >= AUTO_DEDUP_THRESHOLD else None
