from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone

from app.core.config import get_settings
from app.sources.base import FetchResult, SourceObservation, SourcePolicy
from app.sources.catalog import GDELT_WATCHLIST
from app.sources.http import SourceHttpClient

settings = get_settings()


class OpenCorporatesSource:
    name = "opencorporates"
    policy = SourcePolicy(
        polling_interval_seconds=settings.opencorporates_interval_seconds,
        min_request_interval_seconds=settings.opencorporates_request_interval_seconds,
        max_attempts=settings.source_max_attempts,
        base_backoff_seconds=settings.source_base_backoff_seconds,
        max_backoff_seconds=settings.source_max_backoff_seconds,
        circuit_failure_threshold=settings.circuit_failure_threshold,
        circuit_cooldown_seconds=settings.circuit_cooldown_seconds,
    )

    def __init__(self, client: SourceHttpClient, api_token: str | None) -> None:
        self.client = client
        self.api_token = api_token

    async def fetch(self, *, cursor: str | None, limit: int) -> FetchResult:
        if not self.api_token:
            return FetchResult([], metadata={"disabled": True, "reason": "OPEN_CORPORATES_API_TOKEN is not configured", "query_errors": []})
        output: list[SourceObservation] = []
        errors: list[dict[str, object]] = []
        for target in GDELT_WATCHLIST[: min(len(GDELT_WATCHLIST), limit)]:
            try:
                data = await self.client.get_json(
                    "https://api.opencorporates.com/v0.4/companies/search",
                    params={"q": target["name"], "api_token": self.api_token, "per_page": 5},
                )
                companies = (((data or {}).get("results") or {}).get("companies") or []) if isinstance(data, dict) else []
                if not companies:
                    continue
                company = companies[0].get("company", {}) if isinstance(companies[0], dict) else {}
                number = str(company.get("company_number") or "")
                jurisdiction = str(company.get("jurisdiction_code") or "")
                if not number or not jurisdiction:
                    continue
                stable = {
                    "company_number": number,
                    "jurisdiction": jurisdiction,
                    "status": company.get("current_status"),
                    "incorporation_date": company.get("incorporation_date"),
                    "name": company.get("name"),
                }
                digest = hashlib.sha256(json.dumps(stable, sort_keys=True, default=str).encode()).hexdigest()[:24]
                output.append(SourceObservation(
                    source="opencorporates",
                    source_event_id=f"{jurisdiction}:{number}:{digest}",
                    event_type="corporate_registry_snapshot",
                    company_name=target["name"],
                    company_domain=target["domain"],
                    observed_at=datetime.now(timezone.utc),
                    identifiers={
                        "domain": target["domain"],
                        "opencorporates_id": f"{jurisdiction}/{number}",
                    },
                    payload={**stable, "registered_address": company.get("registered_address_in_full"), "registry_url": company.get("registry_url")},
                ))
            except Exception as exc:
                errors.append({"target": target["name"], "error": repr(exc)})
        return FetchResult(output[:limit], metadata={"targets": len(GDELT_WATCHLIST), "query_errors": errors})
