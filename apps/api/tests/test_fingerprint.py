from app.services.fingerprint import canonical_json, signal_fingerprint


def test_canonical_json_ignores_key_order():
    assert canonical_json({"b": 2, "a": 1}) == canonical_json({"a": 1, "b": 2})


def test_fingerprint_is_stable():
    first = signal_fingerprint(
        event_type="executive_hire",
        company_domain="ACME.AI",
        payload={"role": "VP Sales", "person": "Jane"},
    )
    second = signal_fingerprint(
        event_type="executive_hire",
        company_domain="acme.ai",
        payload={"person": "Jane", "role": "VP Sales"},
    )
    assert first == second
