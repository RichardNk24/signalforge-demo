from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone

from app.core.config import get_settings
from app.sources.base import FetchResult, SourceObservation, SourcePolicy
from app.sources.catalog import ASHBY_BOARDS
from app.sources.http import SourceHttpClient

settings = get_settings()


class AshbySource:
    name = "ashby"
    policy = SourcePolicy(
        polling_interval_seconds=settings.ashby_interval_seconds,
        min_request_interval_seconds=settings.ashby_request_interval_seconds,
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
        per_board = max(2, limit // max(1, len(ASHBY_BOARDS)))
        for target in ASHBY_BOARDS:
            try:
                data = await self.client.get_json(
                    f"https://api.ashbyhq.com/posting-api/job-board/{target['board']}",
                    params={"includeCompensation": "true"},
                )
                jobs = data.get("jobs", []) if isinstance(data, dict) else []
                output.extend(_jobs(target, jobs, per_board))
                output.append(_snapshot(target, jobs))
            except Exception as exc:
                errors.append({"target": target["board"], "error": repr(exc)})
        output.sort(key=lambda item: item.observed_at, reverse=True)
        return FetchResult(output[:limit], metadata={"boards": len(ASHBY_BOARDS), "query_errors": errors})


def _stable_job_id(job: dict) -> str:
    url = str(job.get("jobUrl") or job.get("applyUrl") or "")
    return hashlib.sha256(url.encode()).hexdigest()[:24] if url else hashlib.sha256(json.dumps(job, sort_keys=True, default=str).encode()).hexdigest()[:24]


def _jobs(target: dict[str, str], jobs: list[dict], limit: int) -> list[SourceObservation]:
    output: list[SourceObservation] = []
    for job in jobs[:limit]:
        if job.get("isListed") is False:
            continue
        job_id = _stable_job_id(job)
        published = _parse_dt(str(job.get("publishedAt") or ""))
        output.append(SourceObservation(
            source="ashby",
            source_event_id=f"{target['board']}:{job_id}",
            event_type="job_posting",
            company_name=target["name"],
            company_domain=target["domain"],
            observed_at=published,
            identifiers={"domain": target["domain"], "ashby_board": target["board"]},
            payload={
                "job_id": job_id,
                "title": job.get("title"),
                "location": job.get("location"),
                "department": job.get("department"),
                "team": job.get("team"),
                "is_remote": job.get("isRemote"),
                "workplace_type": job.get("workplaceType"),
                "employment_type": job.get("employmentType"),
                "published_at": job.get("publishedAt"),
                "url": job.get("jobUrl"),
                "compensation": job.get("compensation"),
                "ats": "ashby",
            },
        ))
    return output


def _snapshot(target: dict[str, str], jobs: list[dict]) -> SourceObservation:
    listed = [job for job in jobs if job.get("isListed") is not False]
    ids = sorted(_stable_job_id(job) for job in listed)
    digest = hashlib.sha256(json.dumps(ids).encode()).hexdigest()[:24]
    remote = sum(1 for job in listed if bool(job.get("isRemote")))
    departments = sorted({str(job.get("department") or "") for job in listed if job.get("department")})
    now = datetime.now(timezone.utc)
    return SourceObservation(
        source="ashby",
        source_event_id=f"snapshot:{target['board']}:{_snapshot_bucket(now)}:{digest}",
        event_type="hiring_snapshot",
        company_name=target["name"],
        company_domain=target["domain"],
        observed_at=now,
        identifiers={"domain": target["domain"], "ashby_board": target["board"]},
        payload={"ats": "ashby", "open_jobs": len(listed), "remote_jobs": remote, "departments": departments[:30], "job_set_hash": digest},
    )


def _parse_dt(value: str) -> datetime:
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)
    except ValueError:
        return datetime.now(timezone.utc)


def _snapshot_bucket(now: datetime, hours: int = 6) -> str:
    bucket_hour = (now.hour // hours) * hours
    return now.replace(hour=bucket_hour, minute=0, second=0, microsecond=0).strftime("%Y%m%dT%H00Z")
