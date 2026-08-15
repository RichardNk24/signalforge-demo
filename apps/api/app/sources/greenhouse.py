from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone

from app.core.config import get_settings
from app.sources.base import FetchResult, SourceObservation, SourcePolicy
from app.sources.catalog import GREENHOUSE_BOARDS
from app.sources.http import SourceHttpClient

settings = get_settings()


class GreenhouseSource:
    name = "greenhouse"
    policy = SourcePolicy(
        polling_interval_seconds=settings.greenhouse_interval_seconds,
        min_request_interval_seconds=settings.greenhouse_request_interval_seconds,
        max_attempts=settings.source_max_attempts,
        base_backoff_seconds=settings.source_base_backoff_seconds,
        max_backoff_seconds=settings.source_max_backoff_seconds,
        circuit_failure_threshold=settings.circuit_failure_threshold,
        circuit_cooldown_seconds=settings.circuit_cooldown_seconds,
    )

    def __init__(self, client: SourceHttpClient) -> None:
        self.client = client

    async def fetch(self, *, cursor: str | None, limit: int) -> FetchResult:
        observations: list[SourceObservation] = []
        errors: list[dict[str, object]] = []
        per_board = max(2, limit // max(1, len(GREENHOUSE_BOARDS)))
        for target in GREENHOUSE_BOARDS:
            try:
                data = await self.client.get_json(
                    f"https://boards-api.greenhouse.io/v1/boards/{target['board']}/jobs",
                    params={"content": "false"},
                )
                jobs = data.get("jobs", []) if isinstance(data, dict) else []
                observations.extend(_job_observations(target, jobs, per_board))
                observations.append(_snapshot(target, jobs))
            except Exception as exc:
                errors.append({"target": target["board"], "error": repr(exc)})
        observations.sort(key=lambda item: item.observed_at, reverse=True)
        return FetchResult(observations[:limit], metadata={"boards": len(GREENHOUSE_BOARDS), "query_errors": errors})


def _job_observations(target: dict[str, str], jobs: list[dict], limit: int) -> list[SourceObservation]:
    output: list[SourceObservation] = []
    for job in jobs[:limit]:
        job_id = str(job.get("id") or "")
        if not job_id:
            continue
        updated = _parse_dt(str(job.get("updated_at") or ""))
        location = (job.get("location") or {}).get("name") if isinstance(job.get("location"), dict) else None
        output.append(SourceObservation(
            source="greenhouse",
            source_event_id=f"{target['board']}:{job_id}",
            event_type="job_posting",
            company_name=target["name"],
            company_domain=target["domain"],
            observed_at=updated,
            identifiers={"domain": target["domain"], "greenhouse_board": target["board"]},
            payload={
                "job_id": job_id,
                "title": job.get("title"),
                "location": location,
                "url": job.get("absolute_url"),
                "updated_at": job.get("updated_at"),
                "ats": "greenhouse",
            },
        ))
    return output


def _snapshot(target: dict[str, str], jobs: list[dict]) -> SourceObservation:
    ids = sorted(str(job.get("id") or "") for job in jobs if job.get("id") is not None)
    digest = hashlib.sha256(json.dumps(ids).encode()).hexdigest()[:24]
    locations = sorted({str((job.get("location") or {}).get("name") or "") for job in jobs if isinstance(job.get("location"), dict) and (job.get("location") or {}).get("name")})
    now = datetime.now(timezone.utc)
    return SourceObservation(
        source="greenhouse",
        source_event_id=f"snapshot:{target['board']}:{_snapshot_bucket(now)}:{digest}",
        event_type="hiring_snapshot",
        company_name=target["name"],
        company_domain=target["domain"],
        observed_at=now,
        identifiers={"domain": target["domain"], "greenhouse_board": target["board"]},
        payload={"ats": "greenhouse", "open_jobs": len(jobs), "locations": locations[:30], "job_set_hash": digest},
    )


def _parse_dt(value: str) -> datetime:
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)
    except ValueError:
        return datetime.now(timezone.utc)


def _snapshot_bucket(now: datetime, hours: int = 6) -> str:
    bucket_hour = (now.hour // hours) * hours
    return now.replace(hour=bucket_hour, minute=0, second=0, microsecond=0).strftime("%Y%m%dT%H00Z")
