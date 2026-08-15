from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone

from app.core.config import get_settings
from app.sources.base import FetchResult, SourceObservation, SourcePolicy
from app.sources.catalog import FIRST_PARTY_PAGES
from app.sources.http import SourceHttpClient

settings = get_settings()

_SCRIPT = re.compile(r"<(script|style)[^>]*>.*?</\1>", re.I | re.S)
_CHROME = re.compile(r"<(nav|header|footer|noscript|svg)[^>]*>.*?</\1>", re.I | re.S)
_COMMENT = re.compile(r"<!--.*?-->", re.S)
_TAGS = re.compile(r"<[^>]+>")
_SPACE = re.compile(r"\s+")
_LINK = re.compile(r"href=[\"']([^\"']+)[\"']", re.I)


class FirstPartyWebSource:
    name = "first_party_web"
    policy = SourcePolicy(
        polling_interval_seconds=settings.first_party_interval_seconds,
        min_request_interval_seconds=settings.first_party_request_interval_seconds,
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
        for target in FIRST_PARTY_PAGES[:limit]:
            try:
                html = await self.client.get_text(target["url"], headers={"Accept": "text/html,application/xhtml+xml"})
                normalized = _normalize_html(html)
                digest = hashlib.sha256(normalized.encode()).hexdigest()
                output.append(SourceObservation(
                    source="first_party_web",
                    source_event_id=f"{target['domain']}:{target['kind']}:{digest}",
                    event_type="first_party_page_change",
                    company_name=target["name"],
                    company_domain=target["domain"],
                    observed_at=datetime.now(timezone.utc),
                    identifiers={"domain": target["domain"]},
                    payload={
                        "url": target["url"],
                        "page_kind": target["kind"],
                        "content_hash": digest,
                        "text_length": len(normalized),
                        "link_count": len(_LINK.findall(html)),
                        "first_party": True,
                    },
                ))
            except Exception as exc:
                errors.append({"target": target["url"], "error": repr(exc)})
        return FetchResult(output, metadata={"pages": len(FIRST_PARTY_PAGES), "query_errors": errors})


def _normalize_html(html: str) -> str:
    text = _COMMENT.sub(" ", html)
    text = _SCRIPT.sub(" ", text)
    text = _CHROME.sub(" ", text)
    text = _TAGS.sub(" ", text)
    # Ignore common cache-busting/session-like values that otherwise create false page-change signals.
    text = re.sub(r"\b[0-9a-f]{16,}\b", " ", text, flags=re.I)
    text = re.sub(r"\b\d{10,13}\b", " ", text)
    return _SPACE.sub(" ", text).strip()[:500_000]
