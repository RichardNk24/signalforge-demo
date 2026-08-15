from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from difflib import SequenceMatcher
from typing import Any
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.company import Company
from app.models.intelligence import CompanyIntelligence, DerivedSignal
from app.models.resolution import ResolutionDecision
from app.models.source import SourceEvent

settings = get_settings()

CALIBRATION_VERSION = "3.3.1"

# Evidence quality is separate from connector uptime. A source can be healthy while
# contributing weak evidence to a particular inference.
SOURCE_EVIDENCE_WEIGHT: dict[str, float] = {
    "sec_edgar": 1.00,
    "companies_house": 1.00,
    "opencorporates": 0.95,
    "rss": 0.95,
    "first_party_web": 0.90,
    "statuspage": 0.95,
    "greenhouse": 0.92,
    "lever": 0.92,
    "ashby": 0.92,
    "github": 0.88,
    "gdelt": 0.68,
}

_CORPORATE_WORDS = {
    "inc", "incorporated", "corp", "corporation", "company", "co", "limited", "ltd",
    "plc", "technologies", "technology", "holdings", "group", "the", "ai",
}
_STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "has", "in",
    "is", "it", "its", "of", "on", "or", "that", "the", "to", "with", "new", "says",
}


@dataclass(slots=True)
class EventRecord:
    observation_id: UUID
    source: str
    category: str
    first_party: bool
    event_type: str
    observed_at: datetime
    payload: dict[str, Any]
    first_seen_at: datetime | None = None


@dataclass(slots=True)
class Dimension:
    score: float
    direction: str
    evidence_count: int
    metrics: dict[str, Any]
    evidence: list[dict[str, Any]]
    coverage: float = 1.0
    maturity: str = "established"
    independent_evidence_count: int = 0


@dataclass(slots=True)
class StoryCluster:
    fingerprint: str
    representative: EventRecord
    events: list[EventRecord] = field(default_factory=list)
    publishers: set[str] = field(default_factory=set)



def utcnow() -> datetime:
    return datetime.now(timezone.utc)



def clamp(value: float, low: float = 0.0, high: float = 100.0) -> float:
    return round(max(low, min(high, value)), 2)


async def recompute_all(session: AsyncSession) -> int:
    companies = (await session.scalars(select(Company).order_by(Company.created_at.asc()))).all()
    for company in companies:
        await recompute_company(session, company)
    await session.commit()
    return len(companies)


async def recompute_company(session: AsyncSession, company: Company) -> CompanyIntelligence:
    now = utcnow()
    window_start = now - timedelta(days=settings.intelligence_window_days)
    rows = (
        await session.execute(
            select(SourceEvent)
            .join(ResolutionDecision, ResolutionDecision.observation_id == SourceEvent.observation_id)
            .where(
                ResolutionDecision.company_id == company.id,
                SourceEvent.observed_at >= window_start,
                SourceEvent.is_real_data.is_(True),
                SourceEvent.status.in_(("processed", "processed_unresolved")),
            )
            .order_by(SourceEvent.observed_at.desc())
        )
    ).scalars().all()

    events = [
        EventRecord(
            observation_id=row.observation_id,
            source=row.source,
            category=row.source_category,
            first_party=row.first_party,
            event_type=row.event_type,
            observed_at=row.observed_at,
            payload=_loads(row.payload_json),
            first_seen_at=row.first_seen_at,
        )
        for row in rows
    ]

    engineering = _engineering(events, now)
    hiring = _hiring(events, now)
    market = _market(events, now, company.canonical_name)
    corporate = _corporate(events, now)
    first_party = _first_party(events, now)
    risk = _risk(events, now)

    dimensions = {
        "engineering": engineering,
        "hiring": hiring,
        "market": market,
        "corporate": corporate,
        "first_party": first_party,
        "risk": risk,
    }

    positive_weights = {
        "engineering": 0.28,
        "hiring": 0.27,
        "market": 0.19,
        "corporate": 0.16,
        "first_party": 0.10,
    }
    active = [(name, dimensions[name], weight) for name, weight in positive_weights.items() if dimensions[name].evidence_count > 0]
    if active:
        effective = [
            (name, dim, weight, weight * max(0.15, _dimension_confidence(dim)) * max(0.25, dim.coverage))
            for name, dim, weight in active
        ]
        total_effective = sum(item[3] for item in effective)
        raw_positive = sum(dim.score * eff for _, dim, _, eff in effective) / total_effective if total_effective else 50.0
    else:
        raw_positive = 0.0

    sources = sorted({event.source for event in events})
    categories = sorted({event.category for event in events if event.category})
    active_dimension_count = len(active)
    breadth = min(
        1.0,
        0.26
        + min(4, active_dimension_count) * 0.11
        + min(5, len(sources)) * 0.055
        + min(4, len(categories)) * 0.055,
    ) if active else 0.0
    data_coverage = _profile_coverage([dim for _, dim, _ in active])
    signal_maturity = _profile_maturity(data_coverage, len(sources), active_dimension_count)
    independent_evidence = sum(dim.independent_evidence_count for _, dim, _ in active)

    if active:
        # Shrink incomplete/narrow profiles toward a neutral 50 rather than overclaiming.
        calibrated_positive = 50.0 + (raw_positive - 50.0) * breadth * max(0.35, data_coverage)
        risk_penalty = max(0.0, risk.score - 20.0) * 0.14 * max(0.30, _dimension_confidence(risk))
        momentum = clamp(calibrated_positive - risk_penalty)
    else:
        momentum = 0.0

    dimension_confidences = [_dimension_confidence(dim) for _, dim, _ in active]
    mean_dim_confidence = sum(dimension_confidences) / len(dimension_confidences) if dimension_confidences else 0.0
    confidence = (
        round(
            min(
                0.98,
                0.12
                + mean_dim_confidence * 0.50
                + min(5, len(sources)) * 0.045
                + min(20, independent_evidence) * 0.008
                + data_coverage * 0.10,
            ),
            4,
        )
        if events else 0.0
    )

    summary = _summary(momentum, dimensions, risk, signal_maturity)
    evidence = _profile_evidence(dimensions)
    meta = {
        "calibration_version": CALIBRATION_VERSION,
        "data_coverage": round(data_coverage, 4),
        "signal_maturity": signal_maturity,
        "independent_evidence_count": independent_evidence,
        "raw_observation_count": len(events),
        "source_count": len(sources),
        "source_category_count": len(categories),
        "active_dimension_count": active_dimension_count,
        "breadth_factor": round(breadth, 4),
    }
    dimensions_json: dict[str, Any] = {
        key: {
            "score": value.score,
            "direction": value.direction,
            "evidence_count": value.evidence_count,
            "independent_evidence_count": value.independent_evidence_count,
            "confidence": _dimension_confidence(value),
            "coverage": round(value.coverage, 4),
            "maturity": value.maturity,
            "metrics": value.metrics,
        }
        for key, value in dimensions.items()
    }
    dimensions_json["_meta"] = meta

    profile = await session.get(CompanyIntelligence, company.id)
    if profile is None:
        profile = CompanyIntelligence(company_id=company.id, window_start=window_start, window_end=now)
        session.add(profile)
    profile.momentum_score = momentum
    profile.confidence = confidence
    profile.engineering_score = engineering.score
    profile.hiring_score = hiring.score
    profile.market_score = market.score
    profile.corporate_score = corporate.score
    profile.first_party_score = first_party.score
    profile.risk_score = risk.score
    profile.source_count = len(sources)
    profile.evidence_count = len(events)
    profile.summary = summary
    profile.dimensions_json = json.dumps(dimensions_json, separators=(",", ":"), default=str)
    profile.evidence_json = json.dumps(evidence, separators=(",", ":"), default=str)
    profile.window_start = window_start
    profile.window_end = now
    profile.calculated_at = now

    await _upsert_derived_signals(session, company, profile, dimensions, meta, now)
    return profile


async def _upsert_derived_signals(
    session: AsyncSession,
    company: Company,
    profile: CompanyIntelligence,
    dimensions: dict[str, Dimension],
    meta: dict[str, Any],
    now: datetime,
) -> None:
    candidates: list[tuple[str, float, str, str, Dimension]] = []

    if profile.source_count >= 2 and meta["independent_evidence_count"] >= 3:
        candidates.append((
            "multi_source_momentum",
            profile.momentum_score,
            _direction_from_score(profile.momentum_score),
            "Calibrated multi-source momentum",
            Dimension(
                profile.momentum_score,
                _direction_from_score(profile.momentum_score),
                profile.evidence_count,
                dict(meta),
                _loads(profile.evidence_json),
                coverage=float(meta["data_coverage"]),
                maturity=str(meta["signal_maturity"]),
                independent_evidence_count=int(meta["independent_evidence_count"]),
            ),
        ))

    engineering = dimensions["engineering"]
    if engineering.evidence_count > 0:
        if engineering.direction == "learning":
            candidates.append(("engineering_activity", engineering.score, "learning", "Engineering activity", engineering))
        else:
            candidates.append(("engineering_momentum", engineering.score, engineering.direction, "Engineering momentum", engineering))

    hiring = dimensions["hiring"]
    if hiring.evidence_count > 0:
        intensity_score = float(hiring.metrics.get("intensity_score") or 0.0)
        candidates.append((
            "hiring_intensity",
            intensity_score,
            "stable",
            "Hiring intensity",
            Dimension(
                intensity_score,
                "stable",
                hiring.evidence_count,
                {**hiring.metrics, "score_kind": "level"},
                hiring.evidence,
                coverage=hiring.coverage,
                maturity=hiring.maturity,
                independent_evidence_count=hiring.independent_evidence_count,
            ),
        ))
        if bool(hiring.metrics.get("history_sufficient")):
            candidates.append(("hiring_momentum", hiring.score, hiring.direction, "Hiring momentum", hiring))

    labels = {
        "market": ("market_attention", "Market attention"),
        "corporate": ("corporate_activity", "Corporate activity"),
        "first_party": ("first_party_activity", "First-party activity"),
        "risk": ("operational_risk", "Operational risk"),
    }
    for key, (signal_type, label) in labels.items():
        dimension = dimensions[key]
        if dimension.evidence_count > 0:
            candidates.append((signal_type, dimension.score, dimension.direction, label, dimension))

    emitted: set[str] = set()
    for signal_type, score, direction, label, dimension in candidates:
        emitted.add(signal_type)
        existing = await session.scalar(
            select(DerivedSignal).where(
                DerivedSignal.company_id == company.id,
                DerivedSignal.signal_type == signal_type,
            )
        )
        headline = f"{label}: {int(round(score))}/100"
        summary = _dimension_summary(label, dimension)
        first_observed = min(
            (_parse_iso(item.get("observed_at")) for item in dimension.evidence if item.get("observed_at")),
            default=now,
        )
        signal_confidence = profile.confidence if signal_type == "multi_source_momentum" else _dimension_confidence(dimension)
        signal_source_count = profile.source_count if signal_type == "multi_source_momentum" else len({item.get("source") for item in dimension.evidence if item.get("source")})
        metrics = {
            **dimension.metrics,
            "coverage": round(dimension.coverage, 4),
            "maturity": dimension.maturity,
            "independent_evidence_count": dimension.independent_evidence_count,
            "calibration_version": CALIBRATION_VERSION,
        }
        if existing is None:
            existing = DerivedSignal(
                company_id=company.id,
                signal_type=signal_type,
                score=score,
                confidence=signal_confidence,
                direction=direction,
                headline=headline,
                summary=summary,
                source_count=signal_source_count,
                evidence_count=dimension.evidence_count,
                metrics_json=json.dumps(metrics, separators=(",", ":"), default=str),
                evidence_json=json.dumps(dimension.evidence[:15], separators=(",", ":"), default=str),
                first_observed_at=first_observed,
                updated_at=now,
            )
            session.add(existing)
        else:
            changed = (
                abs(existing.score - score) >= 0.5
                or existing.direction != direction
                or existing.evidence_count != dimension.evidence_count
                or existing.summary != summary
            )
            existing.score = score
            existing.confidence = signal_confidence
            existing.direction = direction
            existing.headline = headline
            existing.summary = summary
            existing.source_count = signal_source_count
            existing.evidence_count = dimension.evidence_count
            existing.metrics_json = json.dumps(metrics, separators=(",", ":"), default=str)
            existing.evidence_json = json.dumps(dimension.evidence[:15], separators=(",", ":"), default=str)
            if changed:
                existing.updated_at = now

    query = delete(DerivedSignal).where(DerivedSignal.company_id == company.id)
    if emitted:
        query = query.where(DerivedSignal.signal_type.notin_(emitted))
    await session.execute(query)


# ---------------------------------------------------------------------------
# Dimension calibration
# ---------------------------------------------------------------------------

def _engineering(events: list[EventRecord], now: datetime) -> Dimension:
    rows = [event for event in events if event.source == "github"]
    if not rows:
        return Dimension(0, "stable", 0, {}, [], 0.0, "warming", 0)

    current_start = now - timedelta(hours=24)
    previous_start = now - timedelta(hours=48)
    current = sum(_github_weight(event) for event in rows if event.observed_at >= current_start)
    previous = sum(_github_weight(event) for event in rows if previous_start <= event.observed_at < current_start)
    seven_day = sum(_github_weight(event) for event in rows if event.observed_at >= now - timedelta(days=7))

    tenure_hours = _collection_tenure_hours(rows, now)
    current_coverage = min(1.0, tenure_hours / 24.0)
    previous_coverage = min(1.0, max(0.0, tenure_hours - 24.0) / 24.0)
    comparison_coverage = min(current_coverage, previous_coverage)
    history_sufficient = previous_coverage >= 0.80

    intensity = clamp(18 + min(77, current * 1.35 + max(0.0, seven_day - current) * 0.25))
    acceleration: float | None = None
    if history_sufficient:
        if previous <= 0.0:
            # A fully-covered zero baseline is a real zero; cap the trend rather than invent +3800%.
            acceleration = 100.0 if current > 0 else 0.0
        else:
            acceleration = ((current - previous) / previous) * 100.0
        trend_score = clamp(50 + max(-35.0, min(35.0, acceleration * 0.28)))
        score = clamp(intensity * 0.60 + trend_score * 0.40)
        direction = _direction(acceleration)
    else:
        # Current activity is useful, but without a complete previous window it is not momentum.
        score = clamp(50 + (intensity - 50) * 0.35)
        direction = "learning"

    maturity = _maturity(comparison_coverage)
    return Dimension(
        score,
        direction,
        len(rows),
        {
            "weighted_24h": round(current, 2),
            "previous_24h": round(previous, 2),
            "weighted_7d": round(seven_day, 2),
            "activity_intensity_score": intensity,
            "change_pct": round(acceleration, 1) if acceleration is not None else None,
            "history_sufficient": history_sufficient,
            "current_window_coverage": round(current_coverage, 4),
            "previous_window_coverage": round(previous_coverage, 4),
            "baseline_status": "ready" if history_sufficient else "learning",
            "collection_tenure_hours": round(tenure_hours, 1),
        },
        [_evidence(event) for event in rows[:15]],
        coverage=comparison_coverage,
        maturity=maturity,
        independent_evidence_count=min(len(rows), 30),
    )


def _github_weight(event: EventRecord) -> float:
    if event.event_type == "github_push":
        value = event.payload.get("distinct_size")
        try:
            return max(1.0, min(10.0, float(value or 1)))
        except (TypeError, ValueError):
            return 1.0
    if event.event_type == "github_release":
        return 7.0
    if event.event_type == "github_create":
        return 4.0
    if event.event_type in {"github_fork", "github_public"}:
        return 3.0
    if event.event_type in {"github_pullrequest", "github_pullrequestreview"}:
        return 1.6
    return 1.0


def _hiring(events: list[EventRecord], now: datetime | None = None) -> Dimension:
    now = now or utcnow()
    rows = [event for event in events if event.event_type == "hiring_snapshot"]
    if not rows:
        return Dimension(0, "stable", 0, {}, [], 0.0, "warming", 0)
    rows.sort(key=lambda event: event.observed_at, reverse=True)
    latest = rows[0]
    latest_jobs = _int(latest.payload.get("open_jobs"))

    same_source = [event for event in rows[1:] if event.source == latest.source]
    previous = next((event for event in same_source if (latest.observed_at - event.observed_at).total_seconds() >= 4 * 3600), None)
    previous_jobs = _int(previous.payload.get("open_jobs")) if previous else None

    tenure_hours = _collection_tenure_hours([event for event in rows if event.source == latest.source], now)
    coverage = min(1.0, tenure_hours / 24.0)
    history_sufficient = previous is not None and coverage >= 0.20

    intensity = clamp(18 + math.log10(max(1, latest_jobs) + 1) * 25.5)
    if history_sufficient and previous_jobs is not None:
        delta = latest_jobs - previous_jobs
        pct = (delta / max(1, previous_jobs)) * 100.0
        score = clamp(50 + max(-30, min(30, pct * 1.10)) + max(-15, min(15, delta * 0.55)))
        direction = "up" if delta > 0 else "down" if delta < 0 else "stable"
    else:
        delta = None
        pct = None
        score = 50.0
        direction = "learning"

    return Dimension(
        score,
        direction,
        len(rows),
        {
            "open_jobs": latest_jobs,
            "previous_open_jobs": previous_jobs,
            "delta": delta,
            "change_pct": round(pct, 1) if pct is not None else None,
            "ats": latest.payload.get("ats"),
            "intensity_score": intensity,
            "history_sufficient": history_sufficient,
            "baseline_status": "ready" if history_sufficient else "learning",
            "collection_tenure_hours": round(tenure_hours, 1),
            "snapshot_count": len(rows),
        },
        [_evidence(event) for event in rows[:12]],
        coverage=coverage,
        maturity=_maturity(coverage),
        independent_evidence_count=len(rows),
    )


def _market(events: list[EventRecord], now: datetime, company_name: str = "") -> Dimension:
    rows = [event for event in events if event.source == "gdelt" and event.observed_at >= now - timedelta(days=3)]
    if not rows:
        return Dimension(0, "stable", 0, {}, [], 0.0, "warming", 0)

    relevant: list[EventRecord] = []
    irrelevant = 0
    for event in rows:
        if _news_relevant(event, company_name):
            relevant.append(event)
        else:
            irrelevant += 1
    if not relevant:
        return Dimension(
            0,
            "stable",
            len(rows),
            {
                "articles_72h": len(rows),
                "relevant_articles": 0,
                "filtered_irrelevant": irrelevant,
                "independent_stories": 0,
                "publisher_count": 0,
                "syndicated_articles": 0,
            },
            [],
            coverage=1.0 if _has_backfill(rows, 72) else min(1.0, _collection_tenure_hours(rows, now) / 72.0),
            maturity="established" if _has_backfill(rows, 72) else "warming",
            independent_evidence_count=0,
        )

    clusters = _cluster_news(relevant)
    event_weights = {
        "funding_news": 9.0,
        "acquisition_news": 10.0,
        "executive_news": 6.0,
        "product_news": 5.0,
        "partnership_news": 5.0,
        "expansion_news": 6.0,
        "company_news": 2.0,
    }
    weighted_attention = 0.0
    evidence: list[dict[str, Any]] = []
    publishers: set[str] = set()
    syndicated_articles = 0
    for cluster in clusters:
        publishers.update(cluster.publishers)
        syndicated_articles += max(0, len(cluster.events) - 1)
        story_base = max(event_weights.get(item.event_type, 2.0) for item in cluster.events)
        amplification = min(3.0, math.log2(len(cluster.publishers) + 1) * 1.25)
        weighted_attention += story_base + amplification
        item = _evidence(cluster.representative)
        item.update({
            "story_fingerprint": cluster.fingerprint,
            "cluster_size": len(cluster.events),
            "publisher_count": len(cluster.publishers),
            "is_syndicated": len(cluster.events) > 1,
        })
        evidence.append(item)

    score = clamp(18 + min(67, weighted_attention * 3.25) + min(12, len(clusters) * 1.5))
    coverage = 1.0  # GDELT adapter requests a complete 72h window, including Phase 3.3 rows
    return Dimension(
        score,
        "up" if len(clusters) >= 3 else "stable",
        len(rows),
        {
            "articles_72h": len(rows),
            "relevant_articles": len(relevant),
            "filtered_irrelevant": irrelevant,
            "independent_stories": len(clusters),
            "publisher_count": len(publishers),
            "syndicated_articles": syndicated_articles,
            "weighted_attention": round(weighted_attention, 2),
            "syndication_ratio": round(syndicated_articles / max(1, len(relevant)), 4),
        },
        evidence[:15],
        coverage=coverage,
        maturity=_maturity(coverage),
        independent_evidence_count=len(clusters),
    )


def _corporate(events: list[EventRecord], now: datetime) -> Dimension:
    rows = [event for event in events if event.source in {"sec_edgar", "companies_house", "opencorporates"} and event.observed_at >= now - timedelta(days=30)]
    if not rows:
        return Dimension(0, "stable", 0, {}, [], 0.0, "warming", 0)
    weighted = 0.0
    forms: dict[str, int] = {}
    for event in rows:
        if event.source == "sec_edgar":
            form = str(event.payload.get("form") or event.event_type.removeprefix("sec_")).upper()
            forms[form] = forms.get(form, 0) + 1
            weighted += 8 if form in {"8-K", "10-K"} else 6 if form == "10-Q" else 2
        else:
            weighted += 4
    score = clamp(18 + min(72, weighted * 1.55))
    coverage = 1.0 if any(event.source == "sec_edgar" for event in rows) else min(1.0, _collection_tenure_hours(rows, now) / (30 * 24))
    return Dimension(
        score,
        "up" if weighted >= 12 else "stable",
        len(rows),
        {"events_30d": len(rows), "weighted_activity": round(weighted, 2), "forms": forms},
        [_evidence(event) for event in rows[:15]],
        coverage=coverage,
        maturity=_maturity(coverage),
        independent_evidence_count=len(rows),
    )


def _first_party(events: list[EventRecord], now: datetime) -> Dimension:
    recent = [
        event for event in events
        if event.source in {"rss", "first_party_web"} and event.observed_at >= now - timedelta(days=7)
    ]
    # Backward-compatible calibration for Phase 3.3 data: the earliest observation
    # for each monitored page was the bootstrap fingerprint and must be treated as a
    # baseline even if the old adapter labelled it first_party_page_change.
    web_by_url: dict[str, list[EventRecord]] = {}
    for event in recent:
        if event.source != "first_party_web":
            continue
        key = str(event.payload.get("url") or event.payload.get("page_kind") or event.observation_id)
        web_by_url.setdefault(key, []).append(event)
    retrospective_baselines: set[UUID] = set()
    for page_events in web_by_url.values():
        page_events.sort(key=lambda item: item.first_seen_at or item.observed_at)
        if page_events:
            retrospective_baselines.add(page_events[0].observation_id)

    rows = [
        event for event in recent
        if event.event_type != "first_party_baseline"
        and not bool(event.payload.get("baseline_only"))
        and event.observation_id not in retrospective_baselines
    ]
    baseline_count = len(recent) - len(rows)
    if not rows:
        coverage = min(1.0, _collection_tenure_hours(recent, now) / (7 * 24)) if recent else 0.0
        return Dimension(0, "stable", 0, {"baseline_events_ignored": baseline_count}, [], coverage, _maturity(coverage), 0)
    updates = sum(1 for event in rows if event.source == "rss")
    page_changes = sum(1 for event in rows if event.source == "first_party_web")
    score = clamp(16 + min(74, updates * 7.5 + page_changes * 11))
    observed_span = 0.0
    if rows:
        observed_span = max(0.0, (max(event.observed_at for event in rows) - min(event.observed_at for event in rows)).total_seconds() / 3600.0)
    collection_span = _collection_tenure_hours(rows, now)
    coverage = min(1.0, max(observed_span, collection_span) / (7 * 24))
    return Dimension(
        score,
        "up" if len(rows) >= 3 else "stable",
        len(rows),
        {"first_party_updates_7d": updates, "page_changes_7d": page_changes, "baseline_events_ignored": baseline_count},
        [_evidence(event) for event in rows[:12]],
        coverage=coverage,
        maturity=_maturity(coverage),
        independent_evidence_count=len(rows),
    )

def _risk(events: list[EventRecord], now: datetime) -> Dimension:
    rows = [event for event in events if event.source == "statuspage" and event.observed_at >= now - timedelta(days=7)]
    if not rows:
        return Dimension(0, "stable", 0, {}, [], 0.0, "warming", 0)

    # Statuspage emits a new update for the same incident as status changes. Collapse
    # updates to the latest state before scoring so 1 incident is not counted 6 times.
    latest_by_incident: dict[str, EventRecord] = {}
    for event in rows:
        incident_id = str(event.payload.get("incident_id") or event.observation_id)
        prior = latest_by_incident.get(incident_id)
        if prior is None or event.observed_at > prior.observed_at:
            latest_by_incident[incident_id] = event
    incidents = list(latest_by_incident.values())

    impact_weight = {"critical": 40.0, "major": 26.0, "minor": 11.0, "none": 4.0}
    active_statuses = {"investigating", "identified", "monitoring"}
    contributions: list[tuple[float, EventRecord]] = []
    active = 0
    major_or_critical = 0

    for event in incidents:
        impact = str(event.payload.get("impact") or "none").casefold()
        status = str(event.payload.get("status") or "").casefold()
        if impact in {"major", "critical"}:
            major_or_critical += 1
        is_active = status in active_statuses
        if is_active:
            active += 1

        created = _parse_iso(event.payload.get("created_at")) if event.payload.get("created_at") else event.observed_at
        resolved = _parse_iso(event.payload.get("resolved_at")) if event.payload.get("resolved_at") else None
        end = now if is_active else (resolved or event.observed_at)
        duration_hours = max(0.0, (end - created).total_seconds() / 3600.0)
        age_hours = max(0.0, (now - created).total_seconds() / 3600.0)
        recency_decay = 0.5 ** (age_hours / 72.0)
        duration_factor = 1.0 + min(1.0, math.log1p(duration_hours) / 4.0)
        state_multiplier = 1.55 if is_active else 0.55
        contribution = impact_weight.get(impact, 6.0) * recency_decay * duration_factor * state_multiplier
        contributions.append((contribution, event))

    # Top incidents dominate risk; a huge archive of tiny resolved incidents cannot
    # mechanically saturate the score.
    severity_points = sum(value for value, _ in sorted(contributions, key=lambda row: row[0], reverse=True)[:8])
    score = clamp(100.0 * (1.0 - math.exp(-severity_points / 72.0)))
    evidence = [_evidence(event) for _, event in sorted(contributions, key=lambda row: row[0], reverse=True)[:12]]
    coverage = 1.0  # Statuspage incident feeds provide historical incident state, including old 3.3 rows
    return Dimension(
        score,
        "up" if active > 0 else "stable",
        len(rows),
        {
            "raw_status_updates_7d": len(rows),
            "unique_incidents_7d": len(incidents),
            "duplicate_updates_collapsed": max(0, len(rows) - len(incidents)),
            "active_incidents": active,
            "major_or_critical_incidents": major_or_critical,
            "severity_points": round(severity_points, 2),
        },
        evidence,
        coverage=coverage,
        maturity=_maturity(coverage),
        independent_evidence_count=len(incidents),
    )


# ---------------------------------------------------------------------------
# Evidence calibration helpers
# ---------------------------------------------------------------------------

def _news_relevant(event: EventRecord, company_name: str) -> bool:
    title = str(event.payload.get("title") or "").casefold()
    if not title:
        return False
    matched_company = str(event.payload.get("matched_company") or "").strip()
    name = matched_company or company_name
    tokens = [token for token in re.findall(r"[a-z0-9]+", name.casefold()) if len(token) >= 3 and token not in _CORPORATE_WORDS]
    if not tokens:
        return True
    return any(re.search(rf"\b{re.escape(token)}\b", title) for token in tokens)


def _normalize_story_title(title: str) -> str:
    value = title.casefold()
    value = re.sub(r"https?://\S+", " ", value)
    value = re.sub(r"[^a-z0-9\s]", " ", value)
    words = [word for word in value.split() if word not in _STOPWORDS]
    return " ".join(words[:40])


def _story_similarity(left: str, right: str) -> float:
    if not left or not right:
        return 0.0
    if left == right:
        return 1.0
    lset, rset = set(left.split()), set(right.split())
    jaccard = len(lset & rset) / max(1, len(lset | rset))
    sequence = SequenceMatcher(None, left, right).ratio()
    return max(jaccard, sequence)


def _cluster_news(rows: list[EventRecord]) -> list[StoryCluster]:
    clusters: list[StoryCluster] = []
    for event in sorted(rows, key=lambda item: item.observed_at, reverse=True):
        normalized = _normalize_story_title(str(event.payload.get("title") or event.event_type))
        publisher = _root_domain(str(event.payload.get("publisher_domain") or ""))
        chosen: StoryCluster | None = None
        for cluster in clusters:
            reference = _normalize_story_title(str(cluster.representative.payload.get("title") or cluster.representative.event_type))
            if _story_similarity(normalized, reference) >= 0.78:
                chosen = cluster
                break
        if chosen is None:
            fingerprint = _stable_text_fingerprint(normalized)
            chosen = StoryCluster(fingerprint=fingerprint, representative=event)
            clusters.append(chosen)
        chosen.events.append(event)
        if publisher:
            chosen.publishers.add(publisher)
    return clusters


def _root_domain(domain: str) -> str:
    domain = domain.casefold().strip().split(":", 1)[0].removeprefix("www.")
    parts = [part for part in domain.split(".") if part]
    if len(parts) <= 2:
        return domain
    common_second_level = {"co", "com", "org", "net", "gov", "ac"}
    if len(parts[-1]) == 2 and parts[-2] in common_second_level and len(parts) >= 3:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


def _stable_text_fingerprint(value: str) -> str:
    import hashlib
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:20]


def _collection_tenure_hours(events: list[EventRecord], now: datetime) -> float:
    seen = [event.first_seen_at for event in events if event.first_seen_at is not None]
    if not seen:
        # Unit tests / imported historical fixtures without ingestion timestamps are
        # treated as fully-covered; production SourceEvent rows always have first_seen_at.
        return 10_000.0
    earliest = min(seen)
    return max(0.0, (now - earliest).total_seconds() / 3600.0)


def _has_backfill(events: list[EventRecord], required_hours: int) -> bool:
    for event in events:
        if bool(event.payload.get("historical_backfill")):
            window = _float(event.payload.get("historical_window_hours"))
            if window >= required_hours * 0.8:
                return True
        query_window = _float(event.payload.get("query_timespan_hours"))
        if query_window >= required_hours * 0.8:
            return True
    return False


def _maturity(coverage: float) -> str:
    if coverage < 0.35:
        return "warming"
    if coverage < 0.85:
        return "developing"
    return "established"


def _profile_coverage(dimensions: list[Dimension]) -> float:
    if not dimensions:
        return 0.0
    return round(sum(max(0.0, min(1.0, dim.coverage)) for dim in dimensions) / len(dimensions), 4)


def _profile_maturity(coverage: float, source_count: int, dimension_count: int) -> str:
    if coverage < 0.35 or source_count <= 1:
        return "warming"
    if coverage < 0.78 or dimension_count < 2:
        return "developing"
    return "established"


def _profile_evidence(dimensions: dict[str, Dimension]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    ordered_keys = ("engineering", "hiring", "market", "corporate", "first_party", "risk")
    for key in ordered_keys:
        for item in dimensions[key].evidence:
            identity = str(item.get("story_fingerprint") or item.get("observation_id") or f"{item.get('source')}:{item.get('headline')}")
            if identity in seen:
                continue
            seen.add(identity)
            rows.append(item)
    rows.sort(key=lambda item: str(item.get("observed_at") or ""), reverse=True)
    return rows[:30]


# ---------------------------------------------------------------------------
# Presentation / confidence
# ---------------------------------------------------------------------------

def _summary(momentum: float, dimensions: dict[str, Dimension], risk: Dimension, maturity: str) -> str:
    positives = [(name, dim.score) for name, dim in dimensions.items() if name != "risk" and dim.evidence_count > 0]
    positives.sort(key=lambda item: item[1], reverse=True)
    if not positives:
        return "Insufficient recent evidence to compute a meaningful activity profile."
    labels = {"engineering": "engineering", "hiring": "hiring", "market": "market attention", "corporate": "corporate activity", "first_party": "first-party activity"}
    leaders = " and ".join(labels[name] for name, _ in positives[:2])
    maturity_prefix = "Baseline is still learning; " if maturity == "warming" else "Profile is still developing; " if maturity == "developing" else ""
    risk_suffix = f" Calibrated operational risk is {int(risk.score)}/100." if risk.score >= 35 else ""
    return f"{maturity_prefix}calibrated activity score is {int(momentum)}/100, led by {leaders}.{risk_suffix}"


def _dimension_summary(label: str, dimension: Dimension) -> str:
    metrics = dimension.metrics
    if label == "Hiring intensity":
        return f"{metrics.get('open_jobs', 0)} open roles; this measures hiring level, not acceleration."
    if label == "Hiring momentum":
        return f"Open roles moved from {metrics.get('previous_open_jobs', 0)} to {metrics.get('open_jobs', 0)} ({_signed(metrics.get('change_pct'))})."
    if label == "Engineering activity":
        return f"Weighted GitHub activity is {metrics.get('weighted_24h', 0)} in the current 24h window; prior-window coverage is still incomplete."
    if label == "Engineering momentum":
        return f"Weighted GitHub activity over 7 days is {metrics.get('weighted_7d', 0)}; calibrated 24h change is {_signed(metrics.get('change_pct'))}."
    if label == "Market attention":
        return (
            f"{metrics.get('relevant_articles', 0)} relevant articles collapse to {metrics.get('independent_stories', 0)} independent stories "
            f"across {metrics.get('publisher_count', 0)} publishers."
        )
    if label == "Corporate activity":
        return f"{metrics.get('events_30d', 0)} registry or filing events observed in the last 30 days."
    if label == "Operational risk":
        return (
            f"{metrics.get('unique_incidents_7d', 0)} unique incidents after collapsing {metrics.get('duplicate_updates_collapsed', 0)} repeated status updates; "
            f"{metrics.get('active_incidents', 0)} currently active."
        )
    if label == "First-party activity":
        return f"{metrics.get('first_party_updates_7d', 0)} newsroom updates and {metrics.get('page_changes_7d', 0)} material monitored page changes in the last 7 days."
    if label == "Calibrated multi-source momentum":
        return (
            f"Calibrated from {metrics.get('independent_evidence_count', 0)} independent evidence units with "
            f"{round(float(metrics.get('data_coverage', 0)) * 100)}% data coverage."
        )
    return f"Corroborated by {dimension.independent_evidence_count or dimension.evidence_count} calibrated evidence units."


def _evidence(event: EventRecord) -> dict[str, Any]:
    return {
        "observation_id": str(event.observation_id),
        "source": event.source,
        "source_category": event.category,
        "first_party": event.first_party,
        "event_type": event.event_type,
        "observed_at": event.observed_at.isoformat(),
        "headline": _event_headline(event),
        "url": event.payload.get("url") or event.payload.get("shortlink") or event.payload.get("registry_url"),
    }


def _dimension_confidence(dimension: Dimension) -> float:
    if not dimension.evidence:
        return 0.0
    sources = {str(item.get("source") or "") for item in dimension.evidence if item.get("source")}
    categories = {str(item.get("source_category") or "") for item in dimension.evidence if item.get("source_category")}
    quality_values = [SOURCE_EVIDENCE_WEIGHT.get(str(item.get("source") or ""), 0.70) for item in dimension.evidence]
    mean_quality = sum(quality_values) / len(quality_values) if quality_values else 0.0
    independent = dimension.independent_evidence_count or min(dimension.evidence_count, len(dimension.evidence))
    base = (
        0.18
        + mean_quality * 0.34
        + min(4, len(sources)) * 0.055
        + min(12, independent) * 0.016
        + min(0.08, max(0, len(categories) - 1) * 0.035)
    )
    coverage_factor = 0.55 + 0.45 * max(0.0, min(1.0, dimension.coverage))
    return round(min(0.98, base * coverage_factor), 4)


def _event_headline(event: EventRecord) -> str:
    for key in ("title", "name", "form", "event_type", "description"):
        value = event.payload.get(key)
        if value:
            return str(value)[:180]
    return event.event_type


def _direction(change_pct: float) -> str:
    if change_pct > 12:
        return "up"
    if change_pct < -12:
        return "down"
    return "stable"


def _direction_from_score(score: float) -> str:
    if score >= 60:
        return "up"
    if score <= 35:
        return "down"
    return "stable"


def _signed(value: Any) -> str:
    if value is None:
        return "baseline learning"
    try:
        number = float(value)
        return f"{number:+.1f}%"
    except (TypeError, ValueError):
        return str(value)


def _loads(raw: Any) -> Any:
    if isinstance(raw, (dict, list)):
        return raw
    if raw is None:
        return {}
    try:
        return json.loads(str(raw))
    except (TypeError, ValueError, json.JSONDecodeError):
        return {} if str(raw).lstrip().startswith("{") else []


def _int(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _float(value: Any) -> float:
    try:
        return float(value or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _parse_iso(value: Any) -> datetime:
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).astimezone(timezone.utc)
    except (TypeError, ValueError):
        return utcnow()
