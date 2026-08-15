import argparse
import asyncio
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "apps", "api"))

from app.core.config import get_settings
from app.sources.runner import run_source

settings = get_settings()


async def main() -> None:
    parser = argparse.ArgumentParser(description="Run SignalForge real-data source adapters")
    parser.add_argument("sources", nargs="*", default=settings.ingestion_source_list)
    parser.add_argument("--limit", type=int, default=120)
    args = parser.parse_args()
    for source in args.sources:
        run = await run_source(source, limit=args.limit)
        print(json.dumps({
            "source": run.source,
            "status": run.status,
            "fetched": run.fetched_count,
            "enqueued": run.enqueued_count,
            "skipped": run.skipped_count,
            "errors": run.error_count,
            "details": json.loads(run.details_json or "{}"),
        }, default=str))


if __name__ == "__main__":
    asyncio.run(main())
