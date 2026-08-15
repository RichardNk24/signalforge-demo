from datetime import datetime, timedelta, timezone
from uuid import uuid4

from app.services.intelligence import EventRecord, _engineering, _hiring
from app.sources.first_party import _normalize_html
from app.sources.rss import _parse_feed


def event(*, source: str, event_type: str, observed_at: datetime, payload: dict) -> EventRecord:
    return EventRecord(observation_id=uuid4(), source=source, category={"github": "engineering", "ashby": "talent"}.get(source, "other"), first_party=source == "ashby", event_type=event_type, observed_at=observed_at, payload=payload)


def test_engineering_momentum_detects_recent_acceleration() -> None:
    now = datetime.now(timezone.utc)
    rows = [
        event(source="github", event_type="github_push", observed_at=now - timedelta(hours=2), payload={"distinct_size": 8}),
        event(source="github", event_type="github_release", observed_at=now - timedelta(hours=3), payload={}),
        event(source="github", event_type="github_push", observed_at=now - timedelta(hours=30), payload={"distinct_size": 2}),
    ]
    dimension = _engineering(rows, now)
    assert dimension.direction == "up"
    assert dimension.metrics["weighted_24h"] > dimension.metrics["previous_24h"]
    assert dimension.score > 50


def test_hiring_momentum_uses_snapshot_delta() -> None:
    now = datetime.now(timezone.utc)
    rows = [
        event(source="ashby", event_type="hiring_snapshot", observed_at=now, payload={"open_jobs": 32, "ats": "ashby"}),
        event(source="ashby", event_type="hiring_snapshot", observed_at=now - timedelta(days=2), payload={"open_jobs": 18, "ats": "ashby"}),
    ]
    dimension = _hiring(rows)
    assert dimension.direction == "up"
    assert dimension.metrics["delta"] == 14
    assert dimension.metrics["open_jobs"] == 32


def test_rss_parser_emits_real_first_party_observation() -> None:
    xml = """<?xml version='1.0'?><rss><channel><item><title>New model launch</title><link>https://example.com/news/model</link><guid>abc</guid><pubDate>Fri, 14 Aug 2026 12:00:00 GMT</pubDate></item></channel></rss>"""
    rows = _parse_feed({"name": "Example", "domain": "example.com", "url": "https://example.com/rss.xml"}, xml)
    assert len(rows) == 1
    assert rows[0].event_type == "first_party_update"
    assert rows[0].company_domain == "example.com"
    assert rows[0].payload["first_party"] is True


def test_first_party_normalizer_ignores_script_noise_and_whitespace() -> None:
    html = "<html><script>window.x='volatile'</script><body>  Product   update <style>.x{}</style> </body></html>"
    assert _normalize_html(html) == "Product update"
