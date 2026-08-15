from __future__ import annotations

import asyncio
import random
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any

import httpx


@dataclass(slots=True)
class RequestTelemetry:
    requests_attempted: int = 0
    requests_succeeded: int = 0
    requests_failed: int = 0
    retry_count: int = 0
    rate_limit_count: int = 0
    total_latency_ms: int = 0
    last_status_code: int | None = None
    retry_after_seconds: float | None = None
    rate_limit_reset_at: str | None = None

    def as_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["average_latency_ms"] = (
            round(self.total_latency_ms / self.requests_attempted, 2)
            if self.requests_attempted
            else 0
        )
        return data


class SourceHttpClient:
    """Bounded async HTTP client with pacing, retry/backoff, jitter and telemetry.

    This client intentionally owns request-level resilience. The persistent circuit breaker
    lives one layer above in runner.py so circuit state survives process restarts.
    """

    def __init__(
        self,
        *,
        user_agent: str,
        timeout: float = 20.0,
        max_attempts: int = 4,
        min_request_interval_seconds: float = 0.0,
        base_backoff_seconds: float = 0.8,
        max_backoff_seconds: float = 20.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.user_agent = user_agent
        self.timeout = timeout
        self.max_attempts = max_attempts
        self.min_request_interval_seconds = max(0.0, min_request_interval_seconds)
        self.base_backoff_seconds = max(0.05, base_backoff_seconds)
        self.max_backoff_seconds = max(self.base_backoff_seconds, max_backoff_seconds)
        self.telemetry = RequestTelemetry()
        self._transport = transport
        self._gate = asyncio.Lock()
        self._next_allowed_at = 0.0
        self._client: httpx.AsyncClient | None = None

    def reset_telemetry(self) -> None:
        self.telemetry = RequestTelemetry()

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    def _get_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=self.timeout, follow_redirects=True, transport=self._transport)
        return self._client

    async def _pace(self) -> None:
        async with self._gate:
            now = time.monotonic()
            delay = self._next_allowed_at - now
            if delay > 0:
                await asyncio.sleep(delay)
            self._next_allowed_at = time.monotonic() + self.min_request_interval_seconds

    async def get_json(
        self,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        auth: httpx.Auth | tuple[str, str] | None = None,
    ) -> Any:
        request_headers = {"User-Agent": self.user_agent, "Accept": "application/json"}
        if headers:
            request_headers.update(headers)

        last_error: Exception | None = None
        for attempt in range(1, self.max_attempts + 1):
            await self._pace()
            started = time.perf_counter()
            self.telemetry.requests_attempted += 1
            try:
                response = await self._get_client().get(url, params=params, headers=request_headers, auth=auth)
                elapsed_ms = int((time.perf_counter() - started) * 1000)
                self.telemetry.total_latency_ms += elapsed_ms
                self.telemetry.last_status_code = response.status_code

                rate_limited = _is_rate_limited(response)
                retryable = rate_limited or response.status_code in {429, 500, 502, 503, 504}
                retry_after = _retry_after_seconds(response.headers.get("retry-after"))
                if rate_limited:
                    self.telemetry.rate_limit_count += 1
                    reset_wait, reset_at = _rate_limit_reset(response.headers.get("x-ratelimit-reset"))
                    if reset_at is not None:
                        self.telemetry.rate_limit_reset_at = reset_at
                    if retry_after is None and reset_wait is not None:
                        retry_after = reset_wait
                    if retry_after is not None:
                        self.telemetry.retry_after_seconds = retry_after

                if retryable and attempt < self.max_attempts:
                    self.telemetry.retry_count += 1
                    await asyncio.sleep(self._retry_delay(attempt, retry_after))
                    continue

                response.raise_for_status()
                self.telemetry.requests_succeeded += 1
                return response.json()
            except (httpx.HTTPError, ValueError) as exc:
                if isinstance(exc, httpx.HTTPStatusError):
                    self.telemetry.last_status_code = exc.response.status_code
                last_error = exc
                if attempt >= self.max_attempts:
                    self.telemetry.requests_failed += 1
                    raise
                self.telemetry.retry_count += 1
                await asyncio.sleep(self._retry_delay(attempt, None))

        if last_error:
            raise last_error
        self.telemetry.requests_failed += 1
        raise RuntimeError("request failed without an exception")


    async def get_text(
        self,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        auth: httpx.Auth | tuple[str, str] | None = None,
    ) -> str:
        request_headers = {"User-Agent": self.user_agent, "Accept": "text/plain,text/html,application/xml,text/xml,*/*"}
        if headers:
            request_headers.update(headers)

        last_error: Exception | None = None
        for attempt in range(1, self.max_attempts + 1):
            await self._pace()
            started = time.perf_counter()
            self.telemetry.requests_attempted += 1
            try:
                response = await self._get_client().get(url, params=params, headers=request_headers, auth=auth)
                elapsed_ms = int((time.perf_counter() - started) * 1000)
                self.telemetry.total_latency_ms += elapsed_ms
                self.telemetry.last_status_code = response.status_code

                rate_limited = _is_rate_limited(response)
                retryable = rate_limited or response.status_code in {429, 500, 502, 503, 504}
                retry_after = _retry_after_seconds(response.headers.get("retry-after"))
                if rate_limited:
                    self.telemetry.rate_limit_count += 1
                    reset_wait, reset_at = _rate_limit_reset(response.headers.get("x-ratelimit-reset"))
                    if reset_at is not None:
                        self.telemetry.rate_limit_reset_at = reset_at
                    if retry_after is None and reset_wait is not None:
                        retry_after = reset_wait
                    if retry_after is not None:
                        self.telemetry.retry_after_seconds = retry_after

                if retryable and attempt < self.max_attempts:
                    self.telemetry.retry_count += 1
                    await asyncio.sleep(self._retry_delay(attempt, retry_after))
                    continue

                response.raise_for_status()
                self.telemetry.requests_succeeded += 1
                return response.text
            except httpx.HTTPError as exc:
                if isinstance(exc, httpx.HTTPStatusError):
                    self.telemetry.last_status_code = exc.response.status_code
                last_error = exc
                if attempt >= self.max_attempts:
                    self.telemetry.requests_failed += 1
                    raise
                self.telemetry.retry_count += 1
                await asyncio.sleep(self._retry_delay(attempt, None))

        if last_error:
            raise last_error
        self.telemetry.requests_failed += 1
        raise RuntimeError("request failed without an exception")

    def _retry_delay(self, attempt: int, retry_after: float | None) -> float:
        if retry_after is not None:
            base = min(max(retry_after, 0.0), self.max_backoff_seconds)
        else:
            base = min(self.base_backoff_seconds * (2 ** (attempt - 1)), self.max_backoff_seconds)
        # Full-ish jitter prevents synchronized retries when several workers hit the same limit.
        return min(self.max_backoff_seconds, base + random.uniform(0.0, min(1.0, base * 0.25)))


def _is_rate_limited(response: httpx.Response) -> bool:
    if response.status_code == 429:
        return True
    if response.status_code != 403:
        return False
    remaining = response.headers.get("x-ratelimit-remaining")
    if remaining == "0":
        return True
    try:
        return "rate limit" in response.text.casefold()
    except Exception:
        return False


def _retry_after_seconds(raw: str | None) -> float | None:
    if not raw:
        return None
    raw = raw.strip()
    try:
        return max(0.0, float(raw))
    except ValueError:
        try:
            retry_at = parsedate_to_datetime(raw)
            if retry_at.tzinfo is None:
                retry_at = retry_at.replace(tzinfo=timezone.utc)
            return max(0.0, (retry_at - datetime.now(timezone.utc)).total_seconds())
        except (TypeError, ValueError, OverflowError):
            return None


def _rate_limit_reset(raw: str | None) -> tuple[float | None, str | None]:
    if not raw:
        return None, None
    try:
        reset = datetime.fromtimestamp(float(raw), tz=timezone.utc)
    except (TypeError, ValueError, OverflowError, OSError):
        return None, None
    wait = max(0.0, (reset - datetime.now(timezone.utc)).total_seconds())
    return wait, reset.isoformat()
