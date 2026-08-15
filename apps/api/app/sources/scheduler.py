import asyncio
import json
import time

from app.core.config import get_settings
from app.sources.registry import source_policies
from app.sources.runner import run_source

settings = get_settings()


def log(event: str, **fields: object) -> None:
    print(json.dumps({"event": event, **fields}, default=str, separators=(",", ":")), flush=True)


async def source_loop(source: str, *, interval: int, stagger: float) -> None:
    await asyncio.sleep(stagger)
    while True:
        cycle_started = time.monotonic()
        try:
            run = await run_source(source, limit=settings.ingestion_limit_per_source)
            log(
                "source.run",
                source=source,
                run_id=run.id,
                status=run.status,
                fetched=run.fetched_count,
                enqueued=run.enqueued_count,
                skipped=run.skipped_count,
                errors=run.error_count,
                requests=run.requests_attempted,
                retries=run.retry_count,
                rate_limits=run.rate_limit_count,
                latency_ms=run.latency_ms,
            )
        except Exception as exc:
            log("source.scheduler_error", source=source, error=repr(exc))

        elapsed = time.monotonic() - cycle_started
        await asyncio.sleep(max(5.0, interval - elapsed))


async def main() -> None:
    policies = source_policies()
    configured = [name for name in settings.ingestion_source_list if name in policies]
    log(
        "scheduler.started",
        sources={name: policies[name].polling_interval_seconds for name in configured},
        mode="independent_source_loops",
    )
    tasks = [
        asyncio.create_task(
            source_loop(
                source,
                interval=policies[source].polling_interval_seconds,
                stagger=index * 2.0,
            ),
            name=f"source:{source}",
        )
        for index, source in enumerate(configured)
    ]
    if not tasks:
        log("scheduler.idle", reason="no configured sources")
        while True:
            await asyncio.sleep(3600)
    await asyncio.gather(*tasks)


if __name__ == "__main__":
    asyncio.run(main())
