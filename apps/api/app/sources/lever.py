from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone

from app.core.config import get_settings
from app.sources.base import FetchResult, SourceObservation, SourcePolicy
from app.sources.catalog import LEVER_SITES
from app.sources.http import SourceHttpClient

settings = get_settings()


class LeverSource:
    name = "lever"
    policy = SourcePolicy(
        polling_interval_seconds=settings.lever_interval_seconds,
        min_request_interval_seconds=settings.lever_request_interval_seconds,
        max_attempts=settings.source_max_attempts,
        base_backoff_seconds=settings.source_base_backoff_seconds,
        max_backoff_seconds=settings.source_max_backoff_seconds,
        circuit_failure_threshold=settings.circuit_failure_threshold,
        circuit_cooldown_seconds=settings.circuit_cooldown_seconds,
    )

    def __init__(self, client: SourceHttpClient) -> None:
        self.client = client

    async def fetch(self, *, cursor: str | None, limit: int) -> FetchResult:
        output: list[SourceObservation] = []
        errors: list[dict[str, object]] = []
        per_site = max(2, limit // max(1, len(LEVER_SITES)))
        for target in LEVER_SITES:
            try:
                base = "https://api.eu.lever.co" if target.get("region") == "eu" else "https://api.lever.co"
                data = await self.client.get_json(
                    f"{base}/v0/postings/{target['site']}",
                    params={"mode": "json", "limit": min(100, per_site)},
                )
                jobs = data if isinstance(data, list) else []
                output.extend(_jobs(target, jobs, per_site))
                output.append(_snapshot(target, jobs))
            except Exception as exc:
                errors.append({"target": target["site"], "error": repr(exc)})
        output.sort(key=lambda item: item.observed_at, reverse=True)
        return FetchResult(output[:limit], metadata={"sites": len(LEVER_SITES), "query_errors": errors})


def _jobs(target: dict[str, str], jobs: list[dict], limit: int) -> list[SourceObservation]:
    output: list[SourceObservation] = []
    now = datetime.now(timezone.utc)
    for job in jobs[:limit]:
        job_id = str(job.get("id") or "")
        if not job_id:
            continue
        categories = job.get("categories") or {}
        output.append(SourceObservation(
            source="lever",
            source_event_id=f"{target['site']}:{job_id}",
            event_type="job_posting",
            company_name=target["name"],
            company_domain=target["domain"],
            observed_at=now,
            identifiers={"domain": target["domain"], "lever_site": target["site"]},
            payload={
                "job_id": job_id,
                "title": job.get("text"),
                "location": categories.get("location"),
                "team": categories.get("team"),
                "department": categories.get("department"),
                "commitment": categories.get("commitment"),
                "workplace_type": job.get("workplaceType"),
                "url": job.get("hostedUrl"),
                "ats": "lever",
            },
        ))
    return output


def _snapshot(target: dict[str, str], jobs: list[dict]) -> SourceObservation:
    ids = sorted(str(job.get("id") or "") for job in jobs if job.get("id"))
    digest = hashlib.sha256(json.dumps(ids).encode()).hexdigest()[:24]
    remote = sum(1 for job in jobs if str(job.get("workplaceType") or "").casefold() == "remote")
    teams = sorted({str((job.get("categories") or {}).get("team") or "") for job in jobs if (job.get("categories") or {}).get("team")})
    now = datetime.now(timezone.utc)
    return SourceObservation(
        source="lever",
        source_event_id=f"snapshot:{target['site']}:{_snapshot_bucket(now)}:{digest}",
        event_type="hiring_snapshot",
        company_name=target["name"],
        company_domain=target["domain"],
        observed_at=now,
        identifiers={"domain": target["domain"], "lever_site": target["site"]},
        payload={"ats": "lever", "open_jobs": len(jobs), "remote_jobs": remote, "teams": teams[:30], "job_set_hash": digest},
    )


def _snapshot_bucket(now: datetime, hours: int = 6) -> str:
    bucket_hour = (now.hour // hours) * hours
    return now.replace(hour=bucket_hour, minute=0, second=0, microsecond=0).strftime("%Y%m%dT%H00Z")
