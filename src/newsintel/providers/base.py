"""Shared HTTP client for providers: HTTPS only, timeouts, retries, rate limiting.

Providers raise:
- ``ProviderUnavailable`` when a source cannot be reached or is not configured (no key);
- ``ProviderDataError`` when a response does not have the expected shape.
Callers record these as failed sync units and carry on with other sources.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

import httpx

from newsintel import __version__

USER_AGENT = f"NEWSINTEL/{__version__} (+https://github.com/carlofavalli123-afk/newsentinel)"
MAX_RESPONSE_BYTES = 50 * 1024 * 1024
RETRY_STATUSES = {429, 500, 502, 503, 504}


class ProviderError(Exception):
    """Base class for provider failures."""


class ProviderUnavailable(ProviderError):
    """The source is unreachable, refused the request, or is not configured."""


class ProviderDataError(ProviderError):
    """The source answered with data NEWSINTEL cannot trust."""


@dataclass
class RateLimit:
    """Minimum spacing between requests to one provider."""

    min_interval_s: float
    _last: float = 0.0
    _lock: threading.Lock | None = None

    def __post_init__(self) -> None:
        self._lock = threading.Lock()

    def wait(self, sleep: Callable[[float], None] = time.sleep) -> None:
        assert self._lock is not None
        with self._lock:
            now = time.monotonic()
            delay = self._last + self.min_interval_s - now
            if delay > 0:
                sleep(delay)
            self._last = time.monotonic()


class HttpClient:
    def __init__(
        self,
        provider: str,
        *,
        rate_limit: RateLimit | None = None,
        timeout_s: float = 30.0,
        retries: int = 3,
        backoff_s: float = 1.0,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.provider = provider
        self.rate_limit = rate_limit
        self.retries = retries
        self.backoff_s = backoff_s
        self._sleep = sleep
        self._client = httpx.Client(
            timeout=timeout_s,
            headers={"User-Agent": USER_AGENT},
            follow_redirects=False,
            transport=transport,
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> HttpClient:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def get(self, url: str, params: dict | None = None) -> httpx.Response:
        return self.request("GET", url, params=params)

    def post_json(self, url: str, payload: dict) -> httpx.Response:
        return self.request("POST", url, json=payload)

    def request(self, method: str, url: str, **kwargs) -> httpx.Response:
        if not url.startswith("https://"):
            raise ValueError(f"{self.provider}: only HTTPS URLs are allowed ({url})")
        last_error: str = ""
        for attempt in range(self.retries + 1):
            if self.rate_limit:
                self.rate_limit.wait(self._sleep)
            try:
                response = self._client.request(method, url, **kwargs)
            except httpx.TransportError as exc:
                last_error = f"{type(exc).__name__}: {exc}"
            else:
                if len(response.content) > MAX_RESPONSE_BYTES:
                    raise ProviderDataError(f"{self.provider}: response too large")
                if response.status_code in RETRY_STATUSES:
                    last_error = f"HTTP {response.status_code}"
                    retry_after = _retry_after(response)
                    if attempt < self.retries:
                        self._sleep(retry_after or self.backoff_s * (2**attempt))
                        continue
                elif response.status_code >= 400:
                    raise ProviderUnavailable(
                        f"{self.provider}: HTTP {response.status_code} for {_redact(url)}"
                    )
                else:
                    return response
            if attempt < self.retries:
                self._sleep(self.backoff_s * (2**attempt))
        raise ProviderUnavailable(f"{self.provider}: {last_error} after {self.retries + 1} tries")


def _retry_after(response: httpx.Response) -> float | None:
    value = response.headers.get("Retry-After")
    if value and value.isdigit():
        return min(float(value), 120.0)
    return None


def _redact(url: str) -> str:
    """Strip query strings (they may carry API keys) from messages."""
    return url.split("?", 1)[0]


def parse_float(text: object) -> float | None:
    """Parse a provider number. Placeholders for "no value" return None, never 0."""
    if text is None:
        return None
    s = str(text).strip().replace(",", "")
    if s in {"", ".", "-", "—", "NA", "N/A", "(NA)", "n.a."}:
        return None
    try:
        return float(s)
    except ValueError as exc:
        raise ProviderDataError(f"not a number: {text!r}") from exc
