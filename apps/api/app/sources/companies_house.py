from __future__ import annotations

from datetime import datetime, timezone

from app.core.config import get_settings
from app.sources.base import FetchResult, SourceObservation, SourcePolicy
from app.sources.http import SourceHttpClient


settings = get_settings()


class CompaniesHouseSource:
    name = "companies_house"
    policy = SourcePolicy(polling_interval_seconds=settings.companies_house_interval_seconds, min_request_interval_seconds=settings.companies_house_request_interval_seconds, max_attempts=settings.source_max_attempts, base_backoff_seconds=settings.source_base_backoff_seconds, max_backoff_seconds=settings.source_max_backoff_seconds, circuit_failure_threshold=settings.circuit_failure_threshold, circuit_cooldown_seconds=settings.circuit_cooldown_seconds)

    def __init__(self, client: SourceHttpClient, api_key: str | None, company_numbers: list[str]) -> None:
        self.client = client
        self.api_key = api_key
        self.company_numbers = [value.strip() for value in company_numbers if value.strip()]

    async def fetch(self, *, cursor: str | None, limit: int) -> FetchResult:
        if not self.api_key or not self.company_numbers:
            return FetchResult([], metadata={"disabled": True, "reason": "COMPANIES_HOUSE_API_KEY/company numbers not configured"})
        observations: list[SourceObservation] = []
        errors: list[dict[str, object]] = []
        for company_number in self.company_numbers:
            try:
                profile = await self.client.get_json(
                    f"https://api.company-information.service.gov.uk/company/{company_number}",
                    auth=(self.api_key, ""),
                )
                filings = await self.client.get_json(
                    f"https://api.company-information.service.gov.uk/company/{company_number}/filing-history",
                    params={"items_per_page": min(100, max(1, limit))},
                    auth=(self.api_key, ""),
                )
            except Exception as exc:
                errors.append({"target": company_number, "error": repr(exc)})
                continue
            company_name = str(profile.get("company_name") or company_number)
            for filing in (filings.get("items") or [])[:limit]:
                transaction_id = str(filing.get("transaction_id") or "")
                date = str(filing.get("date") or "")
                observations.append(
                    SourceObservation(
                        source=self.name,
                        source_event_id=transaction_id,
                        event_type=f"companies_house_{str(filing.get('category') or 'filing').casefold()}",
                        company_name=company_name,
                        company_domain=None,
                        observed_at=_date_to_datetime(date),
                        identifiers={"company_number": company_number},
                        payload={
                            "company_number": company_number,
                            "transaction_id": transaction_id,
                            "category": filing.get("category"),
                            "type": filing.get("type"),
                            "description": filing.get("description"),
                            "date": date,
                        },
                    )
                )
        observations.sort(key=lambda item: item.observed_at, reverse=True)
        return FetchResult(observations[:limit], metadata={"companies": len(self.company_numbers), "query_errors": errors})


def _date_to_datetime(value: str) -> datetime:
    try:
        return datetime.strptime(value, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    except ValueError:
        return datetime.now(timezone.utc)
