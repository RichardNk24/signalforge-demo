import asyncio
import json

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from typing import Annotated

from app.api.schemas import (
    ObservationAccepted,
    ObservationCreate,
    ResolutionDecisionOut,
    SignalOut,
    SourceRunOut,
    CompanyIntelligenceOut,
    DerivedSignalOut,
)
from app.core.config import get_settings
from app.db.clickhouse import ping_clickhouse
from app.db.postgres import get_session
from app.db.redis import redis
from app.models.company import Company
from app.models.intelligence import CompanyIntelligence, DerivedSignal
from app.models.resolution import ResolutionDecision, SignalEvidence
from app.models.signal import CanonicalSignal
from app.models.source import SourceEvent, SourceRun, SourceRuntime
from app.services.stream import enqueue_observation
from app.services.intelligence import recompute_all
from app.sources.registry import SOURCE_META, build_sources, source_configured, source_policies
from app.sources.runner import run_source

router = APIRouter()
SessionDep = Annotated[AsyncSession, Depends(get_session)]


@router.get("/health")
async def health(session: SessionDep) -> dict[str, object]:
    # A single AsyncSession is stateful, so only Postgres uses it here. Redis/ClickHouse
    # are independent clients and can be checked concurrently with each other.
    postgres_ok = await _postgres_ping(session)
    redis_ok, clickhouse_ok = await asyncio.gather(_redis_ping(), ping_clickhouse())
    return {
        "status": "ok" if all((postgres_ok, redis_ok, clickhouse_ok)) else "degraded",
        "dependencies": {"postgres": postgres_ok, "redis": redis_ok, "clickhouse": clickhouse_ok},
    }


async def _postgres_ping(session: AsyncSession) -> bool:
    try:
        await session.execute(select(1))
        return True
    except Exception:
        return False


async def _redis_ping() -> bool:
    try:
        return bool(await redis.ping())
    except Exception:
        return False


@router.post("/v1/observations", response_model=ObservationAccepted, status_code=202)
async def ingest_observation(observation: ObservationCreate) -> ObservationAccepted:
    observation_id, stream_id = await enqueue_observation(observation)
    return ObservationAccepted(observation_id=observation_id, stream_id=stream_id)


@router.get("/v1/signals", response_model=list[SignalOut])
async def list_signals(session: SessionDep, limit: int = Query(default=50, ge=1, le=250)) -> list[SignalOut]:
    evidence_counts = (
        select(SignalEvidence.signal_id.label("signal_id"), func.count(SignalEvidence.id).label("evidence_count"))
        .group_by(SignalEvidence.signal_id)
        .subquery()
    )
    rows = (
        await session.execute(
            select(CanonicalSignal, Company, func.coalesce(evidence_counts.c.evidence_count, 0))
            .join(Company, Company.id == CanonicalSignal.company_id)
            .outerjoin(evidence_counts, evidence_counts.c.signal_id == CanonicalSignal.id)
            .order_by(CanonicalSignal.created_at.desc())
            .limit(limit)
        )
    ).all()
    return [
        SignalOut(
            id=signal.id,
            company_id=company.id,
            company_name=company.canonical_name,
            company_domain=company.domain,
            event_type=signal.event_type,
            fingerprint=signal.fingerprint,
            payload=json.loads(signal.payload_json),
            evidence_count=int(evidence_count),
            first_observed_at=signal.first_observed_at,
            created_at=signal.created_at,
        )
        for signal, company, evidence_count in rows
    ]


@router.get("/v1/resolution-decisions", response_model=list[ResolutionDecisionOut])
async def list_resolution_decisions(session: SessionDep, limit: int = Query(default=50, ge=1, le=250)) -> list[ResolutionDecisionOut]:
    rows = (
        await session.execute(
            select(ResolutionDecision, Company)
            .outerjoin(Company, Company.id == ResolutionDecision.company_id)
            .order_by(ResolutionDecision.created_at.desc())
            .limit(limit)
        )
    ).all()
    return [
        ResolutionDecisionOut(
            observation_id=decision.observation_id,
            company_id=decision.company_id,
            company_name=company.canonical_name if company else None,
            outcome=decision.outcome,
            failure_reason=decision.failure_reason,
            confidence=decision.confidence,
            algorithm_version=decision.algorithm_version,
            candidate_count=decision.candidate_count,
            explanation=json.loads(decision.explanation_json),
            created_at=decision.created_at,
        )
        for decision, company in rows
    ]


@router.get("/v1/pipeline-stats")
async def pipeline_stats(session: SessionDep) -> dict[str, object]:
    # Never use asyncio.gather on the same AsyncSession: it represents mutable transaction state.
    company_count = await session.scalar(select(func.count()).select_from(Company))
    signal_count = await session.scalar(select(func.count()).select_from(CanonicalSignal))
    decision_count = await session.scalar(select(func.count()).select_from(ResolutionDecision))
    evidence_count = await session.scalar(select(func.count()).select_from(SignalEvidence))
    source_event_count = await session.scalar(select(func.count()).select_from(SourceEvent))
    intelligence_count = await session.scalar(select(func.count()).select_from(CompanyIntelligence))
    derived_count = await session.scalar(select(func.count()).select_from(DerivedSignal))
    outcomes = (
        await session.execute(
            select(ResolutionDecision.outcome, func.count(ResolutionDecision.id)).group_by(ResolutionDecision.outcome)
        )
    ).all()
    failure_reasons = (
        await session.execute(
            select(ResolutionDecision.failure_reason, func.count(ResolutionDecision.id))
            .where(ResolutionDecision.failure_reason.is_not(None))
            .group_by(ResolutionDecision.failure_reason)
        )
    ).all()
    return {
        "companies": int(company_count or 0),
        "canonical_signals": int(signal_count or 0),
        "resolution_decisions": int(decision_count or 0),
        "evidence_links": int(evidence_count or 0),
        "real_source_events": int(source_event_count or 0),
        "intelligence_profiles": int(intelligence_count or 0),
        "derived_signals": int(derived_count or 0),
        "resolution_outcomes": {outcome: int(count) for outcome, count in outcomes},
        "unresolved_reasons": {reason: int(count) for reason, count in failure_reasons if reason},
    }


@router.get("/v1/sources")
async def list_sources() -> dict[str, object]:
    sources = build_sources()
    policies = source_policies()
    return {
        "sources": [
            {
                "name": name,
                "label": SOURCE_META.get(name, {}).get("label", name),
                "category": SOURCE_META.get(name, {}).get("category", "other"),
                "first_party": bool(SOURCE_META.get(name, {}).get("first_party", False)),
                "mode": "real_public_data",
                "configured": source_configured(name, adapter),
                "polling_interval_seconds": policies[name].polling_interval_seconds,
            }
            for name, adapter in sources.items()
        ]
    }


@router.get("/v1/source-health")
async def source_health(session: SessionDep) -> dict[str, object]:
    sources = build_sources()
    policies = source_policies()
    rows = (
        await session.execute(select(SourceRun).order_by(SourceRun.source, SourceRun.started_at.desc()))
    ).scalars().all()
    latest: dict[str, SourceRun] = {}
    for run in rows:
        latest.setdefault(run.source, run)

    runtimes = {row.source: row for row in (await session.scalars(select(SourceRuntime))).all()}
    output = []
    for name, adapter in sources.items():
        run = latest.get(name)
        runtime = runtimes.get(name)
        details = json.loads(run.details_json or "{}") if run else {}
        policy = policies[name]
        configured = source_configured(name, adapter)
        output.append({
            "source": name,
            "configured": configured,
            "status": run.status if run else "idle",
            "circuit_state": runtime.circuit_state if runtime else "closed",
            "fetched": run.fetched_count if run else 0,
            "new": run.enqueued_count if run else 0,
            "skipped": run.skipped_count if run else 0,
            "errors": run.error_count if run else 0,
            "requests_attempted": run.requests_attempted if run else 0,
            "requests_succeeded": run.requests_succeeded if run else 0,
            "requests_failed": run.requests_failed if run else 0,
            "retry_count": run.retry_count if run else 0,
            "rate_limit_count": run.rate_limit_count if run else 0,
            "latency_ms": run.latency_ms if run else 0,
            "polling_interval_seconds": policy.polling_interval_seconds,
            "request_interval_seconds": policy.min_request_interval_seconds,
            "consecutive_failures": runtime.consecutive_failures if runtime else 0,
            "last_success_at": runtime.last_success_at if runtime else None,
            "last_failure_at": runtime.last_failure_at if runtime else None,
            "rate_limited_until": runtime.rate_limited_until if runtime else None,
            "next_run_at": runtime.next_run_at if runtime else None,
            "last_error": runtime.last_error if runtime else None,
            "last_started_at": run.started_at if run else None,
            "last_finished_at": run.finished_at if run else None,
            "details": details,
        })
    return {"sources": output}


@router.post("/v1/sources/{source_name}/run", response_model=SourceRunOut)
async def trigger_source(
    source_name: str,
    limit: int = Query(default=100, ge=1, le=500),
    force: bool = Query(default=False),
) -> SourceRunOut:
    if source_name not in source_policies():
        raise HTTPException(status_code=404, detail="Unknown source")
    run = await run_source(source_name, limit=limit, force=force)
    return SourceRunOut(
        id=run.id,
        source=run.source,
        status=run.status,
        fetched_count=run.fetched_count,
        enqueued_count=run.enqueued_count,
        skipped_count=run.skipped_count,
        error_count=run.error_count,
        requests_attempted=run.requests_attempted,
        requests_succeeded=run.requests_succeeded,
        requests_failed=run.requests_failed,
        retry_count=run.retry_count,
        rate_limit_count=run.rate_limit_count,
        latency_ms=run.latency_ms,
        details=json.loads(run.details_json or "{}"),
        started_at=run.started_at,
        finished_at=run.finished_at,
    )


@router.get("/v1/source-runs", response_model=list[SourceRunOut])
async def list_source_runs(session: SessionDep, limit: int = Query(default=30, ge=1, le=200)) -> list[SourceRunOut]:
    runs = (
        await session.scalars(select(SourceRun).order_by(SourceRun.started_at.desc()).limit(limit))
    ).all()
    return [
        SourceRunOut(
            id=run.id,
            source=run.source,
            status=run.status,
            fetched_count=run.fetched_count,
            enqueued_count=run.enqueued_count,
            skipped_count=run.skipped_count,
            error_count=run.error_count,
            requests_attempted=run.requests_attempted,
            requests_succeeded=run.requests_succeeded,
            requests_failed=run.requests_failed,
            retry_count=run.retry_count,
            rate_limit_count=run.rate_limit_count,
            latency_ms=run.latency_ms,
            details=json.loads(run.details_json or "{}"),
            started_at=run.started_at,
            finished_at=run.finished_at,
        )
        for run in runs
    ]


@router.get("/v1/intelligence/companies", response_model=list[CompanyIntelligenceOut])
async def intelligence_companies(
    session: SessionDep,
    limit: int = Query(default=50, ge=1, le=250),
) -> list[CompanyIntelligenceOut]:
    rows = (
        await session.execute(
            select(CompanyIntelligence, Company)
            .join(Company, Company.id == CompanyIntelligence.company_id)
            .order_by(CompanyIntelligence.momentum_score.desc(), CompanyIntelligence.calculated_at.desc())
            .limit(limit)
        )
    ).all()
    return [_profile_out(profile, company) for profile, company in rows]


@router.get("/v1/intelligence/companies/{company_id}", response_model=CompanyIntelligenceOut)
async def intelligence_company(company_id: str, session: SessionDep) -> CompanyIntelligenceOut:
    try:
        from uuid import UUID
        parsed = UUID(company_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid company id") from exc
    row = (
        await session.execute(
            select(CompanyIntelligence, Company)
            .join(Company, Company.id == CompanyIntelligence.company_id)
            .where(CompanyIntelligence.company_id == parsed)
        )
    ).first()
    if row is None:
        raise HTTPException(status_code=404, detail="Intelligence profile not found")
    return _profile_out(row[0], row[1])


@router.get("/v1/intelligence/feed", response_model=list[DerivedSignalOut])
async def intelligence_feed(
    session: SessionDep,
    limit: int = Query(default=50, ge=1, le=250),
) -> list[DerivedSignalOut]:
    rows = (
        await session.execute(
            select(DerivedSignal, Company)
            .join(Company, Company.id == DerivedSignal.company_id)
            .order_by(DerivedSignal.updated_at.desc(), DerivedSignal.score.desc())
            .limit(limit)
        )
    ).all()
    return [_derived_out(signal, company) for signal, company in rows]


@router.get("/v1/intelligence/quality")
async def intelligence_quality(session: SessionDep) -> dict[str, object]:
    profiles = (await session.scalars(select(CompanyIntelligence))).all()
    maturity_counts = {"warming": 0, "developing": 0, "established": 0}
    coverages: list[float] = []
    raw_observations = 0
    independent_evidence = 0
    news_articles = independent_stories = syndicated_articles = irrelevant_news = 0
    status_updates = unique_incidents = collapsed_status_updates = 0

    for profile in profiles:
        dimensions = json.loads(profile.dimensions_json or "{}")
        meta = dimensions.get("_meta") or {}
        maturity = str(meta.get("signal_maturity") or "warming")
        maturity_counts[maturity if maturity in maturity_counts else "warming"] += 1
        coverages.append(float(meta.get("data_coverage") or 0.0))
        raw_observations += int(meta.get("raw_observation_count") or profile.evidence_count or 0)
        independent_evidence += int(meta.get("independent_evidence_count") or 0)

        market = (dimensions.get("market") or {}).get("metrics") or {}
        news_articles += int(market.get("relevant_articles") or 0)
        independent_stories += int(market.get("independent_stories") or 0)
        syndicated_articles += int(market.get("syndicated_articles") or 0)
        irrelevant_news += int(market.get("filtered_irrelevant") or 0)

        risk = (dimensions.get("risk") or {}).get("metrics") or {}
        status_updates += int(risk.get("raw_status_updates_7d") or 0)
        unique_incidents += int(risk.get("unique_incidents_7d") or 0)
        collapsed_status_updates += int(risk.get("duplicate_updates_collapsed") or 0)

    average_coverage = sum(coverages) / len(coverages) if coverages else 0.0
    compression_ratio = raw_observations / max(1, independent_evidence)
    return {
        "calibration_version": "3.3.1",
        "profiles": len(profiles),
        "average_data_coverage": round(average_coverage, 4),
        "maturity_counts": maturity_counts,
        "raw_observations": raw_observations,
        "independent_evidence": independent_evidence,
        "evidence_compression_ratio": round(compression_ratio, 2),
        "news": {
            "relevant_articles": news_articles,
            "independent_stories": independent_stories,
            "syndicated_articles": syndicated_articles,
            "filtered_irrelevant": irrelevant_news,
        },
        "operations": {
            "raw_status_updates": status_updates,
            "unique_incidents": unique_incidents,
            "collapsed_updates": collapsed_status_updates,
        },
    }


@router.post("/v1/intelligence/recompute")
async def intelligence_recompute(session: SessionDep) -> dict[str, object]:
    count = await recompute_all(session)
    return {"status": "completed", "companies_recomputed": count, "calibration_version": "3.3.1"}


def _profile_out(profile: CompanyIntelligence, company: Company) -> CompanyIntelligenceOut:
    return CompanyIntelligenceOut(
        company_id=company.id,
        company_name=company.canonical_name,
        company_domain=company.domain,
        momentum_score=profile.momentum_score,
        confidence=profile.confidence,
        engineering_score=profile.engineering_score,
        hiring_score=profile.hiring_score,
        market_score=profile.market_score,
        corporate_score=profile.corporate_score,
        first_party_score=profile.first_party_score,
        risk_score=profile.risk_score,
        source_count=profile.source_count,
        evidence_count=profile.evidence_count,
        summary=profile.summary,
        dimensions=json.loads(profile.dimensions_json or "{}"),
        evidence=json.loads(profile.evidence_json or "[]"),
        calculated_at=profile.calculated_at,
    )


def _derived_out(signal: DerivedSignal, company: Company) -> DerivedSignalOut:
    return DerivedSignalOut(
        id=signal.id,
        company_id=company.id,
        company_name=company.canonical_name,
        company_domain=company.domain,
        signal_type=signal.signal_type,
        score=signal.score,
        confidence=signal.confidence,
        direction=signal.direction,
        headline=signal.headline,
        summary=signal.summary,
        source_count=signal.source_count,
        evidence_count=signal.evidence_count,
        metrics=json.loads(signal.metrics_json or "{}"),
        evidence=json.loads(signal.evidence_json or "[]"),
        first_observed_at=signal.first_observed_at,
        updated_at=signal.updated_at,
    )
