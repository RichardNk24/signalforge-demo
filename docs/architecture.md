# Phase 3.2 architecture notes

## Reliability boundary

Source resilience is split into two layers:

1. **Request layer (`SourceHttpClient`)** — pacing, retries, exponential backoff, jitter, Retry-After, rate-limit classification, request telemetry.
2. **Run layer (`runner.py`)** — source-level circuit breaker, persistent runtime state, edge idempotency, Redis distributed source lock, run provenance.

This separation keeps HTTP mechanics testable without a database while making source health survive scheduler restarts.

## Circuit semantics

- `completed`: reset failure counter, close circuit.
- `degraded` with at least one successful request: remain closed; record failure but preserve availability.
- fully failed run: increment consecutive failure count.
- fully rate-limited run: open immediately and cool down.
- other failures: open after configured consecutive-failure threshold.
- expired open circuit: next run is treated as half-open and closes on success.

## Scheduling

Each source owns a polling interval. Scheduler tasks run independently and are staggered at startup. This prevents a slow GDELT run from delaying SEC/GitHub.

## Concurrency

A Redis `SET NX EX` lock provides one active run per source across API and scheduler processes. Lock release uses compare-and-delete Lua; TTL provides crash recovery.

## Schema ownership

Only API startup calls the temporary lab `Base.metadata.create_all()` bootstrap. Scheduler and worker wait on API health and never perform DDL. A later phase should replace lab bootstrap with Alembic migrations.
