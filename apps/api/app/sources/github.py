from __future__ import annotations

import asyncio
from datetime import datetime, timezone

from app.core.config import get_settings
from app.sources.base import FetchResult, SourceObservation, SourcePolicy
from app.sources.http import SourceHttpClient
from app.sources.catalog import GITHUB_ORGS


settings = get_settings()


class GitHubSource:
    name = "github"
    policy = SourcePolicy(polling_interval_seconds=settings.github_interval_seconds, min_request_interval_seconds=settings.github_request_interval_seconds, max_attempts=settings.source_max_attempts, base_backoff_seconds=settings.source_base_backoff_seconds, max_backoff_seconds=settings.source_max_backoff_seconds, circuit_failure_threshold=settings.circuit_failure_threshold, circuit_cooldown_seconds=settings.circuit_cooldown_seconds)

    def __init__(self, client: SourceHttpClient, token: str | None = None) -> None:
        self.client = client
        self.token = token

    async def _fetch_org(self, target: dict[str, str], limit: int) -> list[SourceObservation]:
        org = target["org"]
        headers = {"X-GitHub-Api-Version": "2026-03-10"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        data = await self.client.get_json(
            f"https://api.github.com/orgs/{org}/events",
            params={"per_page": min(100, max(1, limit))},
            headers=headers,
        )
        if not isinstance(data, list):
            return []
        observations: list[SourceObservation] = []
        for event in data:
            event_id = str(event.get("id") or "")
            event_type = str(event.get("type") or "UnknownEvent")
            created_at = _parse_iso(str(event.get("created_at") or ""))
            repo = (event.get("repo") or {}).get("name")
            payload = event.get("payload") or {}
            observations.append(
                SourceObservation(
                    source=self.name,
                    source_event_id=event_id,
                    event_type=f"github_{event_type.replace('Event', '').casefold()}",
                    company_name=target["name"],
                    company_domain=target["domain"],
                    observed_at=created_at,
                    identifiers={"github_org": org, "domain": target["domain"]},
                    payload={
                        "github_org": org,
                        "event_id": event_id,
                        "event_type": event_type,
                        "repo": repo,
                        "action": payload.get("action"),
                        "ref": payload.get("ref"),
                        "distinct_size": payload.get("distinct_size"),
                        "public": event.get("public", True),
                    },
                )
            )
        return observations

    async def fetch(self, *, cursor: str | None, limit: int) -> FetchResult:
        per_org = max(1, min(40, limit // max(1, len(GITHUB_ORGS)) + 1))
        # GitHub recommends avoiding excessive concurrency. Keep this demo connector deliberately bounded.
        observations: list[SourceObservation] = []
        errors: list[dict[str, object]] = []
        for target in GITHUB_ORGS:
            try:
                observations.extend(await self._fetch_org(target, per_org))
            except Exception as exc:
                errors.append({"target": target["org"], "error": repr(exc)})
            await asyncio.sleep(0.15)
        observations.sort(key=lambda item: item.observed_at, reverse=True)
        unique: dict[str, SourceObservation] = {}
        for item in observations:
            unique.setdefault(item.source_event_id, item)
        return FetchResult(list(unique.values())[:limit], metadata={"orgs": len(GITHUB_ORGS), "query_errors": errors})


def _parse_iso(value: str) -> datetime:
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)
    except ValueError:
        return datetime.now(timezone.utc)
