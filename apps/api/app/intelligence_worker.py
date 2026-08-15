import asyncio
import json
import time

from app.core.config import get_settings
from app.db.postgres import SessionLocal
from app.services.intelligence import recompute_all

settings = get_settings()


def log(event: str, **fields: object) -> None:
    print(json.dumps({"event": event, **fields}, default=str, separators=(",", ":")), flush=True)


async def main() -> None:
    log("intelligence.started", interval_seconds=settings.intelligence_interval_seconds)
    while True:
        started = time.perf_counter()
        try:
            async with SessionLocal() as session:
                companies = await recompute_all(session)
            log("intelligence.recomputed", companies=companies, processing_ms=int((time.perf_counter() - started) * 1000))
        except Exception as exc:
            log("intelligence.error", error=repr(exc))
        await asyncio.sleep(max(10, settings.intelligence_interval_seconds))


if __name__ == "__main__":
    asyncio.run(main())
