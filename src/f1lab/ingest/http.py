"""A small HTTP client with a request rate limit and retries.

Jolpica allows a burst of 4 requests per second and 500 per hour, so the
default spacing is conservative. 429 and 5xx responses are retried with
backoff, honouring Retry-After when the server sends it.
"""

from __future__ import annotations

import time
from collections.abc import Callable

import requests

USER_AGENT = "f1-prediction-lab (https://github.com/ManasKoti/f1-prediction-lab)"


class FetchError(RuntimeError):
    pass


class RateLimitedClient:
    def __init__(
        self,
        min_interval: float = 0.4,
        max_retries: int = 5,
        backoff: float = 2.0,
        timeout: float = 30.0,
        session: requests.Session | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.min_interval = min_interval
        self.max_retries = max_retries
        self.backoff = backoff
        self.timeout = timeout
        self.session = session or requests.Session()
        self.session.headers.setdefault("User-Agent", USER_AGENT)
        self._sleep = sleep
        self._clock = clock
        self._last_request: float | None = None
        self.requests_made = 0

    def _wait_for_slot(self) -> None:
        if self._last_request is None:
            return
        elapsed = self._clock() - self._last_request
        if elapsed < self.min_interval:
            self._sleep(self.min_interval - elapsed)

    def get_json(self, url: str, params: dict | None = None) -> dict:
        delay = self.backoff
        for attempt in range(self.max_retries + 1):
            self._wait_for_slot()
            self._last_request = self._clock()
            self.requests_made += 1
            try:
                response = self.session.get(url, params=params, timeout=self.timeout)
            except requests.RequestException as exc:
                if attempt == self.max_retries:
                    raise FetchError(f"GET {url} failed: {exc}") from exc
                self._sleep(delay)
                delay *= 2
                continue

            if response.status_code == 200:
                return response.json()

            retryable = response.status_code == 429 or response.status_code >= 500
            if not retryable or attempt == self.max_retries:
                raise FetchError(f"GET {url} returned {response.status_code}")

            retry_after = response.headers.get("Retry-After")
            wait = float(retry_after) if retry_after and retry_after.isdigit() else delay
            self._sleep(wait)
            delay *= 2

        raise FetchError(f"GET {url} failed after {self.max_retries} retries")
