from datetime import datetime, timedelta, timezone
from uuid import uuid4

from app.services.intelligence import EventRecord, _engineering, _first_party, _hiring, _market, _risk


def event(*, source: str, event_type: str, observed_at: datetime, payload: dict, first_seen_at: datetime | None = None) -> EventRecord:
    categories = {"github": "engineering", "gdelt": "news", "statuspage": "operations", "ashby": "talent"}
    return EventRecord(
        observation_id=uuid4(),
        source=source,
        category=categories.get(source, "other"),
        first_party=source in {"statuspage", "ashby"},
        event_type=event_type,
        observed_at=observed_at,
        payload=payload,
        first_seen_at=first_seen_at,
    )


def test_engineering_does_not_invent_huge_growth_without_prior_coverage() -> None:
    now = datetime.now(timezone.utc)
    rows = [
        event(
            source="github",
            event_type="github_push",
            observed_at=now - timedelta(minutes=20),
            first_seen_at=now - timedelta(hours=2),
            payload={"distinct_size": 8},
        ),
        event(
            source="github",
            event_type="github_release",
            observed_at=now - timedelta(hours=1),
            first_seen_at=now - timedelta(hours=2),
            payload={},
        ),
    ]
    dimension = _engineering(rows, now)
    assert dimension.direction == "learning"
    assert dimension.metrics["change_pct"] is None
    assert dimension.metrics["baseline_status"] == "learning"
    assert dimension.score < 80


def test_hiring_separates_intensity_from_momentum() -> None:
    now = datetime.now(timezone.utc)
    rows = [
        event(
            source="ashby",
            event_type="hiring_snapshot",
            observed_at=now,
            first_seen_at=now - timedelta(hours=1),
            payload={"open_jobs": 746, "ats": "ashby"},
        )
    ]
    dimension = _hiring(rows, now)
    assert dimension.metrics["intensity_score"] > 80
    assert dimension.score == 50
    assert dimension.direction == "learning"
    assert dimension.metrics["history_sufficient"] is False


def test_market_collapses_syndication_and_filters_irrelevant_titles() -> None:
    now = datetime.now(timezone.utc)
    common = "The hidden dangers of buy now pay later for Klarna users"
    rows = [
        event(
            source="gdelt",
            event_type="company_news",
            observed_at=now - timedelta(hours=2),
            payload={"title": common, "publisher_domain": f"station{i}.com", "query_timespan_hours": 72},
        )
        for i in range(8)
    ]
    rows.append(
        event(
            source="gdelt",
            event_type="company_news",
            observed_at=now - timedelta(hours=3),
            payload={"title": "Hyde Park Winter Wonderland tickets go on sale", "publisher_domain": "example.com", "query_timespan_hours": 72},
        )
    )
    dimension = _market(rows, now, "Klarna")
    assert dimension.metrics["articles_72h"] == 9
    assert dimension.metrics["filtered_irrelevant"] == 1
    assert dimension.metrics["independent_stories"] == 1
    assert dimension.metrics["syndicated_articles"] == 7
    assert dimension.independent_evidence_count == 1
    assert dimension.score < 60


def test_operational_risk_collapses_multiple_updates_of_same_incident() -> None:
    now = datetime.now(timezone.utc)
    rows = []
    for hours, status in ((4, "investigating"), (3, "identified"), (2, "resolved")):
        rows.append(
            event(
                source="statuspage",
                event_type="service_incident",
                observed_at=now - timedelta(hours=hours),
                payload={
                    "incident_id": "incident-1",
                    "impact": "major",
                    "status": status,
                    "created_at": (now - timedelta(hours=5)).isoformat(),
                    "resolved_at": (now - timedelta(hours=2)).isoformat() if status == "resolved" else None,
                    "historical_backfill": True,
                    "historical_window_hours": 168,
                },
            )
        )
    dimension = _risk(rows, now)
    assert dimension.metrics["raw_status_updates_7d"] == 3
    assert dimension.metrics["unique_incidents_7d"] == 1
    assert dimension.metrics["duplicate_updates_collapsed"] == 2
    assert dimension.metrics["active_incidents"] == 0
    assert dimension.score < 80


def test_existing_phase33_first_web_observation_is_retroactive_baseline() -> None:
    now = datetime.now(timezone.utc)
    first = event(
        source="first_party_web",
        event_type="first_party_page_change",
        observed_at=now - timedelta(hours=2),
        first_seen_at=now - timedelta(hours=2),
        payload={"url": "https://example.com/changelog", "content_hash": "abc"},
    )
    dimension = _first_party([first], now)
    assert dimension.evidence_count == 0
    assert dimension.metrics["baseline_events_ignored"] == 1
    assert dimension.score == 0
