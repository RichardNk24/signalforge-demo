import uuid
from datetime import datetime, timezone

from app.models.signal import CanonicalSignal
from app.services.event_dedup import score_event


def test_semantically_similar_executive_hire_scores_high():
    candidate = CanonicalSignal(
        id=uuid.uuid4(),
        company_id=uuid.uuid4(),
        event_type="executive_hire",
        fingerprint="a" * 64,
        payload_json='{"person":"Jane Smith","role":"VP Sales","previous_company":"Stripe"}',
        first_observed_at=datetime(2026, 8, 13, 15, 30, tzinfo=timezone.utc),
    )
    match = score_event(
        incoming_payload={
            "person": "Jane C. Smith",
            "title": "Vice President of Sales",
            "previous_employer": "Stripe",
            "headline": "Former Stripe leader Jane Smith joins Acme AI",
        },
        incoming_observed_at=datetime(2026, 8, 13, 16, 5, tzinfo=timezone.utc),
        candidate=candidate,
    )
    assert match.score > 0.65


def test_different_person_scores_lower():
    candidate = CanonicalSignal(
        id=uuid.uuid4(),
        company_id=uuid.uuid4(),
        event_type="executive_hire",
        fingerprint="b" * 64,
        payload_json='{"person":"Jane Smith","role":"VP Sales","previous_company":"Stripe"}',
        first_observed_at=datetime(2026, 8, 13, 15, 30, tzinfo=timezone.utc),
    )
    match = score_event(
        incoming_payload={"person": "John Doe", "role": "Chief Financial Officer"},
        incoming_observed_at=datetime(2026, 8, 13, 16, 5, tzinfo=timezone.utc),
        candidate=candidate,
    )
    assert match.score < 0.6
