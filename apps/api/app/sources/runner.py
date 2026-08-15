from __future__ import annotations

import json
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.api.schemas import CompanyHint, ObservationCreate
from app.db.postgres import SessionLocal
from app.db.redis import redis
from app.models.source import SourceCursor, SourceEvent, SourceRun, SourceRuntime
from app.services.stream import enqueue_observation
from app.sources.registry import SOURCE_META, build_sources, source_policies


def utcnow() -> datetime:
    return datetime.now(timezone.utc)




async def run_source(source_name: str, *, limit: int = 100, force: bool = False) -> SourceRun:
    policies = source_policies()
    policy = policies.get(source_name)
    if policy is None:
        raise ValueError(f"Unknown source: {source_name}")

    lock_key = f"signalforge:source-lock:{source_name}"
    lock_token = str(uuid.uuid4())
    lock_ttl = max(120, min(1800, int(policy.polling_interval_seconds)))
    acquired = await redis.set(lock_key, lock_token, nx=True, ex=lock_ttl)
    if not acquired:
        now = utcnow()
        async with SessionLocal() as session:
            run = SourceRun(
                source=source_name,
                status="already_running",
                details_json=json.dumps({"reason": "distributed_source_lock"}, separators=(",", ":")),
                started_at=now,
                finished_at=now,
            )
            session.add(run)
            await session.commit()
            await session.refresh(run)
            return run

    try:
        return await _run_source_locked(source_name, limit=limit, force=force)
    finally:
        await _release_source_lock(lock_key, lock_token)


async def _release_source_lock(key: str, token: str) -> None:
    script = """
    if redis.call('get', KEYS[1]) == ARGV[1] then
        return redis.call('del', KEYS[1])
    end
    return 0
    """
    try:
        await redis.eval(script, 1, key, token)
    except Exception:
        # TTL guarantees eventual release even if Redis disappears during cleanup.
        pass


async def _run_source_locked(source_name: str, *, limit: int = 100, force: bool = False) -> SourceRun:
    sources = build_sources()
    adapter = sources.get(source_name)
    if adapter is None:
        raise ValueError(f"Unknown source: {source_name}")

    client = getattr(adapter, "client", None)
    if client is not None:
        client.reset_telemetry()

    now = utcnow()
    async with SessionLocal() as session:
        runtime = await session.get(SourceRuntime, source_name)
        if runtime is None:
            runtime = SourceRuntime(source=source_name)
            session.add(runtime)
            await session.flush()

        # OPEN -> HALF_OPEN only after the cooldown. Manual runs still honor the circuit
        # unless force=true is explicitly requested by an operator.
        if runtime.circuit_state == "open" and runtime.rate_limited_until:
            if runtime.rate_limited_until > now and not force:
                run = SourceRun(
                    source=source_name,
                    status="circuit_open",
                    details_json=json.dumps(
                        {
                            "reason": "circuit_open",
                            "retry_at": runtime.rate_limited_until.isoformat(),
                            "consecutive_failures": runtime.consecutive_failures,
                        },
                        separators=(",", ":"),
                    ),
                    started_at=now,
                    finished_at=now,
                )
                session.add(run)
                runtime.next_run_at = runtime.rate_limited_until
                await session.commit()
                await session.refresh(run)
                await _close_adapter(adapter)
                return run
            runtime.circuit_state = "half_open"

        cursor_row = await session.scalar(select(SourceCursor).where(SourceCursor.source == source_name))
        cursor_before = cursor_row.cursor_value if cursor_row else None
        run = SourceRun(source=source_name, status="running", cursor_before=cursor_before, started_at=now)
        session.add(run)
        await session.commit()
        await session.refresh(run)
        run_id = run.id

    fetched = enqueued = skipped = errors = 0
    metadata: dict[str, Any] = {}
    next_cursor: str | None = cursor_before
    started = time.perf_counter()
    status = "failed"

    try:
        result = await adapter.fetch(cursor=cursor_before, limit=limit)
        metadata = dict(result.metadata)
        next_cursor = result.next_cursor or cursor_before
        fetched = len(result.observations)
        query_errors = metadata.get("query_errors", [])
        adapter_error_count = len(query_errors) if isinstance(query_errors, list) else int(query_errors or 0)
        errors += adapter_error_count

        for item in result.observations:
            if not item.source_event_id:
                skipped += 1
                continue

            source_meta = SOURCE_META.get(item.source, {})
            payload = dict(item.payload)
            payload.setdefault("source_event_id", item.source_event_id)
            payload.setdefault(
                "provenance",
                {
                    "source": item.source,
                    "source_event_id": item.source_event_id,
                    "source_category": source_meta.get("category", "other"),
                    "first_party": bool(source_meta.get("first_party", False)),
                    "is_real_data": True,
                },
            )

            observation_id = uuid.uuid4()
            effective_event_type = item.event_type
            async with SessionLocal() as session:
                # A first-party page's first crawl establishes a baseline. It is not a
                # content-change signal. Only a later, different fingerprint can become
                # first_party_page_change. This avoids the classic monitor bootstrap false positive.
                if item.source == "first_party_web" and item.event_type == "first_party_page_change":
                    prior_rows = (await session.scalars(
                        select(SourceEvent)
                        .where(
                            SourceEvent.source == "first_party_web",
                            SourceEvent.company_domain == item.company_domain,
                        )
                        .order_by(SourceEvent.first_seen_at.desc())
                        .limit(25)
                    )).all()
                    target_url = str(payload.get("url") or "")
                    prior = next(
                        (row for row in prior_rows if str(_payload_value(row.payload_json, "url") or "") == target_url),
                        None,
                    )
                    if prior is None:
                        effective_event_type = "first_party_baseline"
                        payload["baseline_only"] = True
                        payload["baseline_reason"] = "first_observation_for_monitored_page"
                    else:
                        payload["baseline_only"] = False
                        payload["previous_content_hash"] = _payload_hash(prior.payload_json)

                ledger = SourceEvent(
                    observation_id=observation_id,
                    source=item.source,
                    source_event_id=item.source_event_id,
                    source_category=str(source_meta.get("category", "other")),
                    event_type=effective_event_type,
                    company_name=item.company_name,
                    company_domain=item.company_domain,
                    observed_at=item.observed_at,
                    payload_json=json.dumps(payload, default=str, separators=(",", ":")),
                    first_party=bool(source_meta.get("first_party", False)),
                    is_real_data=True,
                )
                try:
                    session.add(ledger)
                    await session.commit()
                except IntegrityError:
                    await session.rollback()
                    existing = await session.scalar(
                        select(SourceEvent).where(
                            SourceEvent.source == item.source,
                            SourceEvent.source_event_id == item.source_event_id,
                        )
                    )
                    if existing is None or existing.status != "enqueue_failed":
                        skipped += 1
                        continue
                    observation_id = existing.observation_id
                    effective_event_type = existing.event_type
                    existing.status = "queued"
                    # Preserve the newest payload when retrying a previously failed enqueue.
                    existing.payload_json = json.dumps(payload, default=str, separators=(",", ":"))
                    await session.commit()

            observation = ObservationCreate(
                source=item.source,
                event_type=effective_event_type,
                company=CompanyHint(
                    name=item.company_name,
                    domain=item.company_domain,
                    identifiers=item.identifiers,
                ),
                observed_at=item.observed_at,
                payload=payload,
            )
            try:
                await enqueue_observation(observation, observation_id=observation_id)
                enqueued += 1
            except Exception as exc:
                errors += 1
                metadata.setdefault("enqueue_errors", []).append({"observation_id": str(observation_id), "error": repr(exc)})
                async with SessionLocal() as session:
                    ledger = await session.scalar(select(SourceEvent).where(SourceEvent.observation_id == observation_id))
                    if ledger:
                        ledger.status = "enqueue_failed"
                        await session.commit()

        telemetry = client.telemetry.as_dict() if client is not None else {}
        metadata["http"] = telemetry
        request_successes = int(telemetry.get("requests_succeeded", 0))
        request_attempts = int(telemetry.get("requests_attempted", 0))

        if metadata.get("disabled"):
            status = "disabled"
        elif errors == 0:
            status = "completed"
        elif request_attempts > 0 and request_successes == 0 and fetched == 0:
            status = "failed"
        else:
            status = "degraded"
    except Exception as exc:
        errors += 1
        metadata = {"error": repr(exc), **metadata}
        if client is not None:
            metadata["http"] = client.telemetry.as_dict()
        status = "failed"
    finally:
        await _close_adapter(adapter)

    elapsed_ms = int((time.perf_counter() - started) * 1000)
    telemetry = metadata.get("http", {}) if isinstance(metadata.get("http", {}), dict) else {}
    rate_limit_count = int(telemetry.get("rate_limit_count", 0))
    requests_attempted = int(telemetry.get("requests_attempted", 0))
    requests_succeeded = int(telemetry.get("requests_succeeded", 0))
    requests_failed = int(telemetry.get("requests_failed", 0))
    retry_count = int(telemetry.get("retry_count", 0))

    async with SessionLocal() as session:
        run = await session.get(SourceRun, run_id)
        if run is None:
            raise RuntimeError("source run disappeared")
        runtime = await session.get(SourceRuntime, source_name)
        if runtime is None:
            runtime = SourceRuntime(source=source_name)
            session.add(runtime)

        run.status = status
        run.fetched_count = fetched
        run.enqueued_count = enqueued
        run.skipped_count = skipped
        run.error_count = errors
        run.requests_attempted = requests_attempted
        run.requests_succeeded = requests_succeeded
        run.requests_failed = requests_failed
        run.retry_count = retry_count
        run.rate_limit_count = rate_limit_count
        run.latency_ms = elapsed_ms
        run.cursor_after = next_cursor
        run.details_json = json.dumps(metadata, default=str, separators=(",", ":"))
        run.finished_at = utcnow()

        if next_cursor is not None:
            cursor_row = await session.scalar(select(SourceCursor).where(SourceCursor.source == source_name))
            if cursor_row is None:
                session.add(SourceCursor(source=source_name, cursor_value=next_cursor))
            else:
                cursor_row.cursor_value = next_cursor

        _update_runtime(runtime, adapter.policy, status, metadata, run.finished_at, requests_succeeded, rate_limit_count)
        await session.commit()
        await session.refresh(run)
        return run



def _payload_value(raw: str, key: str) -> Any:
    try:
        payload = json.loads(raw or "{}")
    except (TypeError, ValueError, json.JSONDecodeError):
        return None
    return payload.get(key) if isinstance(payload, dict) else None


def _payload_hash(raw: str) -> str | None:
    value = _payload_value(raw, "content_hash")
    return str(value) if value else None


def _update_runtime(
    runtime: SourceRuntime,
    policy,
    status: str,
    metadata: dict[str, Any],
    finished_at: datetime,
    requests_succeeded: int,
    rate_limit_count: int,
) -> None:
    runtime.next_run_at = finished_at + timedelta(seconds=policy.polling_interval_seconds)
    first_error = _first_error(metadata)

    if status in {"completed", "disabled"}:
        runtime.circuit_state = "closed"
        runtime.consecutive_failures = 0
        runtime.rate_limited_until = None
        if status == "completed":
            runtime.last_success_at = finished_at
        runtime.last_error = None
        return

    if status == "degraded" and requests_succeeded > 0:
        # Partial source failure should be visible but should not poison the circuit.
        runtime.circuit_state = "closed"
        runtime.consecutive_failures = 0
        runtime.last_success_at = finished_at
        runtime.last_failure_at = finished_at
        runtime.last_error = first_error
        if rate_limit_count:
            runtime.rate_limited_until = runtime.next_run_at
        return

    runtime.consecutive_failures += 1
    runtime.last_failure_at = finished_at
    runtime.last_error = first_error

    # A run where every request was rate-limited is immediately cooled down; ordinary
    # failures require N consecutive failed runs before opening the circuit.
    should_open = rate_limit_count > 0 or runtime.consecutive_failures >= policy.circuit_failure_threshold
    if should_open:
        runtime.circuit_state = "open"
        retry_after = _retry_after(metadata)
        cooldown = retry_after if retry_after is not None else policy.circuit_cooldown_seconds
        cooldown = max(float(policy.polling_interval_seconds), float(cooldown))
        runtime.rate_limited_until = finished_at + timedelta(seconds=cooldown)
        runtime.next_run_at = runtime.rate_limited_until
    else:
        runtime.circuit_state = "closed"


def _first_error(metadata: dict[str, Any]) -> str | None:
    query_errors = metadata.get("query_errors")
    if isinstance(query_errors, list) and query_errors:
        return str(query_errors[0].get("error") if isinstance(query_errors[0], dict) else query_errors[0])[:1000]
    if metadata.get("error"):
        return str(metadata["error"])[:1000]
    return None


def _retry_after(metadata: dict[str, Any]) -> float | None:
    http = metadata.get("http")
    if not isinstance(http, dict):
        return None
    value = http.get("retry_after_seconds")
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


async def _close_adapter(adapter: object) -> None:
    client = getattr(adapter, "client", None)
    if client is not None and hasattr(client, "aclose"):
        try:
            await client.aclose()
        except Exception:
            pass
