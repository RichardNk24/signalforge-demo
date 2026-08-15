from __future__ import annotations

import asyncio
import hashlib
from datetime import datetime, timezone
from urllib.parse import urlparse

from app.core.config import get_settings
from app.sources.base import FetchResult, SourceObservation, SourcePolicy
from app.sources.http import SourceHttpClient
from app.sources.watchlist import GDELT_WATCHLIST


settings = get_settings()


class GdeltSource:
    name = "gdelt"
    policy = SourcePolicy(polling_interval_seconds=settings.gdelt_interval_seconds, min_request_interval_seconds=settings.gdelt_request_interval_seconds, max_attempts=settings.source_max_attempts, base_backoff_seconds=settings.source_base_backoff_seconds, max_backoff_seconds=settings.source_max_backoff_seconds, circuit_failure_threshold=settings.circuit_failure_threshold, circuit_cooldown_seconds=settings.circuit_cooldown_seconds)
    endpoint = "https://api.gdeltproject.org/api/v2/doc/doc"

    def __init__(self, client: SourceHttpClient) -> None:
        self.client = client

    async def _fetch_company(self, company: dict[str, str], limit: int) -> list[SourceObservation]:
        # Queries are intentionally narrow: we prefer defensible company-linked observations
        # over pretending generic NER is solved before the semantic/LLM phase.
        query = f'"{company["name"]}" (raises OR funding OR acquires OR acquisition OR appoints OR launches OR partnership OR expands)'
        data = await self.client.get_json(
            self.endpoint,
            params={
                "query": query,
                "mode": "artlist",
                "maxrecords": min(50, max(1, limit)),
                "format": "json",
                "sort": "datedesc",
                "timespan": "3d",
            },
        )
        articles = data.get("articles", []) if isinstance(data, dict) else []
        results: list[SourceObservation] = []
        for article in articles:
            url = str(article.get("url") or "").strip()
            title = str(article.get("title") or "").strip()
            if not url or not title:
                continue
            seen = _parse_gdelt_date(str(article.get("seendate") or ""))
            source_event_id = hashlib.sha256(url.encode("utf-8")).hexdigest()
            results.append(
                SourceObservation(
                    source=self.name,
                    source_event_id=source_event_id,
                    event_type=_classify_title(title),
                    company_name=company["name"],
                    company_domain=company["domain"],
                    observed_at=seen,
                    identifiers={"domain": company["domain"]},
                    payload={
                        "title": title,
                        "url": url,
                        "publisher_domain": article.get("domain") or urlparse(url).netloc,
                        "language": article.get("language"),
                        "source_country": article.get("sourcecountry"),
                        "source_event_id": source_event_id,
                        "matched_company": company["name"],
                        "query_timespan_hours": 72,
                        "historical_backfill": True,
                        "historical_window_hours": 72,
                    },
                )
            )
        return results

    async def fetch(self, *, cursor: str | None, limit: int) -> FetchResult:
        per_company = max(1, min(20, limit // max(1, len(GDELT_WATCHLIST)) + 1))
        observations: list[SourceObservation] = []
        errors: list[dict[str, object]] = []
        for company in GDELT_WATCHLIST:
            try:
                observations.extend(await self._fetch_company(company, per_company))
            except Exception as exc:
                errors.append({"target": company["name"], "error": repr(exc)})
            # Avoid bursting the public endpoint from the scheduler.
            await asyncio.sleep(0.18)
        observations.sort(key=lambda item: item.observed_at, reverse=True)
        unique: dict[str, SourceObservation] = {}
        for item in observations:
            unique.setdefault(item.source_event_id, item)
        output = list(unique.values())[:limit]
        return FetchResult(output, next_cursor=None, metadata={"watchlist": len(GDELT_WATCHLIST), "query_errors": errors})


def _parse_gdelt_date(value: str) -> datetime:
    value = value.strip()
    for fmt in ("%Y%m%dT%H%M%SZ", "%Y%m%d%H%M%S"):
        try:
            return datetime.strptime(value, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            pass
    return datetime.now(timezone.utc)


def _classify_title(title: str) -> str:
    text = title.casefold()
    if any(word in text for word in ("raises", "funding", "series a", "series b", "series c", "financing")):
        return "funding_news"
    if any(word in text for word in ("acquires", "acquisition", "acquired", "merger")):
        return "acquisition_news"
    if any(word in text for word in ("appoints", "appointed", "joins as", "named ceo", "named cto")):
        return "executive_news"
    if any(word in text for word in ("launches", "launch", "unveils", "released")):
        return "product_news"
    if any(word in text for word in ("partnership", "partners with", "collaboration")):
        return "partnership_news"
    if any(word in text for word in ("expands", "expansion", "opens office")):
        return "expansion_news"
    return "company_news"
