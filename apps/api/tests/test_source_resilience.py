import httpx
import pytest

from app.sources.http import SourceHttpClient, _is_rate_limited, _rate_limit_reset, _retry_after_seconds


def test_rate_limit_detection_handles_429_and_github_403() -> None:
    assert _is_rate_limited(httpx.Response(429)) is True
    assert _is_rate_limited(httpx.Response(403, headers={"x-ratelimit-remaining": "0"})) is True
    assert _is_rate_limited(httpx.Response(403, text="API rate limit exceeded")) is True
    assert _is_rate_limited(httpx.Response(403, text="Forbidden")) is False


def test_retry_after_supports_fractional_seconds() -> None:
    assert _retry_after_seconds("2.5") == 2.5
    assert _retry_after_seconds(None) is None
    assert _retry_after_seconds("not-a-date") is None
    wait, reset_at = _rate_limit_reset("4102444800")
    assert wait is not None and wait > 0
    assert reset_at is not None


@pytest.mark.asyncio
async def test_client_retries_rate_limit_then_succeeds() -> None:
    calls = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(429, headers={"retry-after": "0"}, request=request)
        return httpx.Response(200, json={"ok": True}, request=request)

    client = SourceHttpClient(
        user_agent="SignalForge-test",
        max_attempts=3,
        min_request_interval_seconds=0,
        base_backoff_seconds=0.01,
        max_backoff_seconds=0.02,
        transport=httpx.MockTransport(handler),
    )
    try:
        result = await client.get_json("https://example.test/data")
    finally:
        await client.aclose()

    assert result == {"ok": True}
    assert calls == 2
    assert client.telemetry.requests_attempted == 2
    assert client.telemetry.requests_succeeded == 1
    assert client.telemetry.retry_count == 1
    assert client.telemetry.rate_limit_count == 1
