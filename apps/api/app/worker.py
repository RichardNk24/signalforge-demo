import asyncio
import json
import time
import uuid
from datetime import datetime

from redis.exceptions import ResponseError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.core.config import get_settings
from app.db.clickhouse import insert_observation
from app.db.postgres import SessionLocal
from app.db.redis import redis
from app.models.resolution import SignalEvidence
from app.models.source import SourceEvent
from app.models.signal import CanonicalSignal
from app.services.entity_resolution import ResolutionOutcome, resolve_company
from app.services.event_dedup import DEDUP_ALGORITHM_VERSION, find_duplicate_signal
from app.services.fingerprint import signal_fingerprint

settings = get_settings()
CONSUMER_NAME = f"worker-{uuid.uuid4()}"


def log_event(event: str, **fields: object) -> None:
    print(json.dumps({"event": event, **fields}, default=str, separators=(",", ":")), flush=True)


async def ensure_group() -> None:
    try:
        await redis.xgroup_create(
            settings.stream_name,
            settings.consumer_group,
            id="0-0",
            mkstream=True,
        )
    except ResponseError as exc:
        if "BUSYGROUP" not in str(exc):
            raise




async def _mark_source_event(session, observation_id: uuid.UUID, status: str) -> None:
    source_event = await session.scalar(select(SourceEvent).where(SourceEvent.observation_id == observation_id))
    if source_event is not None:
        source_event.status = status

async def _attach_evidence(
    *,
    session,
    observation_id: uuid.UUID,
    signal: CanonicalSignal,
    similarity: float,
    match_method: str,
) -> None:
    session.add(
        SignalEvidence(
            observation_id=observation_id,
            signal_id=signal.id,
            similarity=similarity,
            match_method=match_method,
        )
    )
    await session.flush()


async def process_message(message_id: str, fields: dict[str, str]) -> None:
    started = time.perf_counter()
    observation_id = uuid.UUID(fields["observation_id"])
    observed_at = datetime.fromisoformat(fields["observed_at"])
    ingested_at = datetime.fromisoformat(fields["ingested_at"])
    payload = json.loads(fields["payload"])

    log_event(
        "observation.received",
        message_id=message_id,
        observation_id=observation_id,
        source=fields["source"],
        event_type=fields["event_type"],
    )

    async with SessionLocal() as session:
        existing_evidence = await session.scalar(
            select(SignalEvidence).where(SignalEvidence.observation_id == observation_id)
        )
        if existing_evidence is not None:
            await _mark_source_event(session, observation_id, "processed")
            await session.commit()
            await redis.xack(settings.stream_name, settings.consumer_group, message_id)
            log_event(
                "observation.replayed",
                observation_id=observation_id,
                signal_id=existing_evidence.signal_id,
            )
            return

        resolution = await resolve_company(
            session,
            observation_id=observation_id,
            name=fields["company_name"],
            domain=fields.get("company_domain") or None,
            identifiers=json.loads(fields.get("company_identifiers") or "{}"),
            source=fields["source"],
        )

        if resolution.company is None or resolution.outcome == ResolutionOutcome.UNRESOLVED:
            await _mark_source_event(session, observation_id, "processed_unresolved")
            await session.commit()
            processing_ms = max(0, int((time.perf_counter() - started) * 1000))
            await insert_observation(
                [
                    observation_id,
                    fields["source"],
                    fields["event_type"],
                    None,
                    fields["company_name"],
                    fields.get("company_domain") or "",
                    observed_at,
                    ingested_at,
                    fields["payload"],
                    fields["fingerprint"],
                    processing_ms,
                ]
            )
            await redis.xack(settings.stream_name, settings.consumer_group, message_id)
            log_event(
                "entity.unresolved",
                observation_id=observation_id,
                confidence=round(resolution.confidence, 4),
                failure_reason=resolution.failure_reason.value if resolution.failure_reason else None,
                processing_ms=processing_ms,
            )
            return

        company = resolution.company
        duplicate = await find_duplicate_signal(
            session,
            company_id=company.id,
            event_type=fields["event_type"],
            payload=payload,
            observed_at=observed_at,
        )

        if duplicate is not None:
            signal = duplicate.signal
            dedup_score = duplicate.score
            match_method = DEDUP_ALGORITHM_VERSION
            log_event(
                "signal.deduplicated",
                observation_id=observation_id,
                signal_id=signal.id,
                score=round(dedup_score, 4),
            )
        else:
            # Exact fingerprints are still useful as a stable identity for newly-created signals,
            # but they are no longer our only deduplication strategy.
            fingerprint = signal_fingerprint(
                event_type=fields["event_type"],
                company_domain=company.domain,
                payload=payload,
            )
            signal = CanonicalSignal(
                company_id=company.id,
                event_type=fields["event_type"],
                fingerprint=fingerprint,
                payload_json=fields["payload"],
                first_observed_at=observed_at,
            )
            try:
                async with session.begin_nested():
                    session.add(signal)
                    await session.flush()
                dedup_score = 1.0
                match_method = "new_signal"
                log_event(
                    "signal.created",
                    observation_id=observation_id,
                    signal_id=signal.id,
                    company_id=company.id,
                )
            except IntegrityError:
                # SAVEPOINT keeps the resolution decision alive while another worker wins
                # the exact-fingerprint race.
                signal = await session.scalar(
                    select(CanonicalSignal).where(CanonicalSignal.fingerprint == fingerprint)
                )
                if signal is None:
                    raise
                dedup_score = 1.0
                match_method = "exact_fingerprint_race"

        await _attach_evidence(
            session=session,
            observation_id=observation_id,
            signal=signal,
            similarity=dedup_score,
            match_method=match_method,
        )

        await _mark_source_event(session, observation_id, "processed")
        await session.commit()

    processing_ms = max(0, int((time.perf_counter() - started) * 1000))
    await insert_observation(
        [
            observation_id,
            fields["source"],
            fields["event_type"],
            company.id,
            fields["company_name"],
            fields.get("company_domain") or "",
            observed_at,
            ingested_at,
            fields["payload"],
            fields["fingerprint"],
            processing_ms,
        ]
    )
    await redis.xack(settings.stream_name, settings.consumer_group, message_id)
    log_event(
        "observation.acked",
        observation_id=observation_id,
        company_id=company.id,
        resolution_outcome=resolution.outcome.value,
        resolution_confidence=round(resolution.confidence, 4),
        processing_ms=processing_ms,
    )


async def run() -> None:
    await ensure_group()
    log_event("worker.started", worker_id=CONSUMER_NAME)

    while True:
        messages = await redis.xreadgroup(
            groupname=settings.consumer_group,
            consumername=CONSUMER_NAME,
            streams={settings.stream_name: ">"},
            count=100,
            block=5000,
        )
        for _, entries in messages:
            for message_id, fields in entries:
                try:
                    await process_message(message_id, fields)
                except Exception as exc:
                    log_event("observation.failed", message_id=message_id, error=repr(exc))
                    await asyncio.sleep(0.25)


if __name__ == "__main__":
    asyncio.run(run())
