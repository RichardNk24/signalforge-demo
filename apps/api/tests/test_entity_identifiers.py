from app.services.entity_resolution import _normalize_identifier


def test_identifier_normalization():
    assert _normalize_identifier("ticker", " NVDA ") == "nvda"
    assert _normalize_identifier("sec_cik", "0001045810") == "1045810"
    assert _normalize_identifier("github_org", "ClickHouse") == "clickhouse"
    assert _normalize_identifier("domain", "https://www.clickhouse.com/about") == "clickhouse.com"
