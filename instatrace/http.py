"""Async HTTP plumbing: polite rate limiting, retries and error classification."""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import Any

import httpx

from .config import AppConfig

RETRY_STATUS_CODES = frozenset({429, 500, 502, 503, 504, 522, 524})


class HttpError(RuntimeError):
    """Raised when a request fails after all retries."""

    def __init__(self, message: str, *, status_code: int | None = None, url: str = "") -> None:
        super().__init__(message)
        self.status_code = status_code
        self.url = url


class RateLimiter:
    """Asynchronous token bucket shared by every request in a scan."""

    def __init__(self, rate: float, burst: int = 2) -> None:
        self.rate = max(0.05, float(rate))
        self.capacity = max(1, int(burst))
        self._tokens = float(self.capacity)
        self._updated = time.monotonic()
        self._lock = asyncio.Lock()
        self.waited = 0.0

    async def acquire(self, tokens: float = 1.0) -> float:
        """Block until ``tokens`` are available; returns seconds waited."""
        waited = 0.0
        async with self._lock:
            while True:
                now = time.monotonic()
                elapsed = now - self._updated
                self._updated = now
                self._tokens = min(self.capacity, self._tokens + elapsed * self.rate)
                if self._tokens >= tokens:
                    self._tokens -= tokens
                    self.waited += waited
                    return waited
                delay = (tokens - self._tokens) / self.rate
                waited += delay
                await asyncio.sleep(delay)


@dataclass
class HttpSettings:
    """Per-client overrides for tests and one-off scans."""

    timeout: float = 20.0
    retries: int = 3
    backoff: float = 1.5
    rate_limit: float = 1.5
    concurrency: int = 2
    headers: dict[str, str] = field(default_factory=dict)
    transport: httpx.AsyncBaseTransport | None = None
    proxy: str | None = None
    verify: bool = True

    @classmethod
    def from_config(cls, config: AppConfig) -> HttpSettings:
        return cls(
            timeout=config.request_timeout,
            retries=config.max_retries,
            rate_limit=config.rate_limit,
            concurrency=config.concurrency,
            headers={
                "User-Agent": config.user_agent,
                "Accept": "text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8",
                "Accept-Language": "en-US,en;q=0.9",
            },
            proxy=config.proxy,
            verify=config.verify_tls,
        )


def build_client(settings: HttpSettings) -> httpx.AsyncClient:
    """Create a configured :class:`httpx.AsyncClient`."""
    kwargs: dict[str, Any] = {
        "timeout": httpx.Timeout(settings.timeout, connect=min(10.0, settings.timeout)),
        "follow_redirects": True,
        "headers": dict(settings.headers),
        "verify": settings.verify,
        "limits": httpx.Limits(
            max_connections=max(2, settings.concurrency * 2),
            max_keepalive_connections=max(1, settings.concurrency),
        ),
    }
    if settings.transport is not None:
        kwargs["transport"] = settings.transport
    if settings.proxy:
        kwargs["proxy"] = settings.proxy
    return httpx.AsyncClient(**kwargs)


def _retry_after_seconds(response: httpx.Response) -> float | None:
    header = response.headers.get("retry-after", "").strip()
    if not header:
        return None
    try:
        return max(0.0, float(header))
    except ValueError:
        return None


async def request_with_retry(
    client: httpx.AsyncClient,
    method: str,
    url: str,
    *,
    retries: int = 3,
    backoff: float = 1.5,
    rate_limiter: RateLimiter | None = None,
    **kwargs: Any,
) -> httpx.Response:
    """Perform a request, retrying transient failures with exponential backoff.

    Raises:
        HttpError: when every attempt failed or the status is non-retryable 4xx.
    """
    attempts = max(1, retries + 1)
    last_error: Exception | None = None

    for attempt in range(attempts):
        if rate_limiter is not None:
            await rate_limiter.acquire()
        try:
            response = await client.request(method, url, **kwargs)
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            last_error = exc
            if attempt == attempts - 1:
                raise HttpError(f"Network error contacting {url}: {exc}", url=url) from exc
            await asyncio.sleep(backoff ** attempt)
            continue

        if response.status_code in RETRY_STATUS_CODES and attempt < attempts - 1:
            delay = _retry_after_seconds(response)
            await asyncio.sleep(delay if delay is not None else backoff ** attempt)
            continue
        if response.status_code in RETRY_STATUS_CODES:
            raise HttpError(
                f"HTTP {response.status_code} from {url} (rate limited or unavailable)",
                status_code=response.status_code,
                url=url,
            )
        if response.status_code >= 400:
            raise HttpError(
                f"HTTP {response.status_code} from {url}",
                status_code=response.status_code,
                url=url,
            )
        return response

    raise HttpError(f"Request to {url} failed: {last_error}", url=url)  # pragma: no cover


__all__ = [
    "HttpError",
    "HttpSettings",
    "RateLimiter",
    "build_client",
    "request_with_retry",
]
