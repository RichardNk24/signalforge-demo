from __future__ import annotations

from datetime import datetime, timezone

from app.core.config import get_settings
from app.sources.base import FetchResult, SourceObservation, SourcePolicy
from app.sources.catalog import STATUSPAGES
from app.sources.http import SourceHttpClient

settings = get_settings()


class StatusPageSource:
    name = "statuspage"
    policy = SourcePolicy(
        polling_interval_seconds=settings.statuspage_interval_seconds,
        min_request_interval_seconds=settings.statuspage_request_interval_seconds,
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
        per_target = max(1, limit // max(1, len(STATUSPAGES)))
        for target in STATUSPAGES:
            try:
                data = await self.client.get_json(target["url"])
                incidents = data.get("incidents", []) if isinstance(data, dict) else []
                for incident in incidents[:per_target]:
                    incident_id = str(incident.get("id") or "")
                    updated_at = str(incident.get("updated_at") or incident.get("created_at") or "")
                    if not incident_id:
                        continue
                    output.append(SourceObservation(
                        source="statuspage",
                        source_event_id=f"{incident_id}:{updated_at}",
                        event_type="service_incident",
                        company_name=target["name"],
                        company_domain=target["domain"],
                        observed_at=_parse_dt(updated_at),
                        identifiers={"domain": target["domain"]},
                        payload={
                            "incident_id": incident_id,
                            "name": incident.get("name"),
                            "status": incident.get("status"),
                            "impact": incident.get("impact"),
                            "shortlink": incident.get("shortlink"),
                            "created_at": incident.get("created_at"),
                            "updated_at": updated_at,
                            "resolved_at": incident.get("resolved_at"),
                            "historical_backfill": True,
                            "historical_window_hours": 168,
                            "first_party": True,
                        },
                    ))
            except Exception as exc:
                errors.append({"target": target["url"], "error": repr(exc)})
        output.sort(key=lambda item: item.observed_at, reverse=True)
        return FetchResult(output[:limit], metadata={"statuspages": len(STATUSPAGES), "query_errors": errors})


def _parse_dt(value: str) -> datetime:
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)
    except ValueError:
        return datetime.now(timezone.utc)
