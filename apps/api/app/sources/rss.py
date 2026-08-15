from __future__ import annotations

import hashlib
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

from app.core.config import get_settings
from app.sources.base import FetchResult, SourceObservation, SourcePolicy
from app.sources.catalog import RSS_FEEDS
from app.sources.http import SourceHttpClient

settings = get_settings()


class RssSource:
    name = "rss"
    policy = SourcePolicy(
        polling_interval_seconds=settings.rss_interval_seconds,
        min_request_interval_seconds=settings.rss_request_interval_seconds,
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
        per_feed = max(1, limit // max(1, len(RSS_FEEDS)))
        for target in RSS_FEEDS:
            try:
                text = await self.client.get_text(target["url"], headers={"Accept": "application/rss+xml, application/atom+xml, text/xml"})
                observations.extend(_parse_feed(target, text)[:per_feed])
            except Exception as exc:
                errors.append({"target": target["url"], "error": repr(exc)})
        observations.sort(key=lambda item: item.observed_at, reverse=True)
        return FetchResult(observations[:limit], metadata={"feeds": len(RSS_FEEDS), "query_errors": errors})


def _parse_feed(target: dict[str, str], text: str) -> list[SourceObservation]:
    root = ET.fromstring(text)
    items = root.findall(".//item")
    if not items:
        # Atom feeds use namespaces; matching by local-name keeps this dependency-free.
        items = [node for node in root.iter() if node.tag.rsplit("}", 1)[-1] == "entry"]
    output: list[SourceObservation] = []
    for item in items:
        values: dict[str, str] = {}
        links: list[str] = []
        for child in list(item):
            key = child.tag.rsplit("}", 1)[-1].casefold()
            if key == "link":
                href = child.attrib.get("href") or (child.text or "")
                if href:
                    links.append(href.strip())
            elif child.text:
                values[key] = child.text.strip()
        title = values.get("title") or "Untitled update"
        link = next((value for value in links if value), values.get("link", ""))
        guid = values.get("guid") or values.get("id") or link or title
        event_id = hashlib.sha256(guid.encode()).hexdigest()
        published = values.get("pubdate") or values.get("published") or values.get("updated") or ""
        output.append(SourceObservation(
            source="rss",
            source_event_id=event_id,
            event_type="first_party_update",
            company_name=target["name"],
            company_domain=target["domain"],
            observed_at=_parse_dt(published),
            identifiers={"domain": target["domain"]},
            payload={"title": title, "url": link, "feed_url": target["url"], "published_at": published, "first_party": True, "historical_backfill": True, "historical_window_hours": 72},
        ))
    return output


def _parse_dt(value: str) -> datetime:
    if not value:
        return datetime.now(timezone.utc)
    try:
        parsed = parsedate_to_datetime(value)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    except (TypeError, ValueError, OverflowError):
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)
        except ValueError:
            return datetime.now(timezone.utc)
