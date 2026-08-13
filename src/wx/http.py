"""Throttled, retrying HTTP GET shared by every data-source client.

Lifted verbatim out of `iem_client.py` when the forecast stage needed the same
behaviour against the same host. Nothing here is source-specific: the caller
supplies the URL, the params, a label for logging, and a validator that decides
whether a 200 body is actually the payload or an error rendered as prose.
"""

from __future__ import annotations

import logging
import random
import time
from typing import Callable

import requests

from .config import Fetch

log = logging.getLogger(__name__)

# Status codes worth trying again; anything else is a client-side mistake.
RETRYABLE_STATUS = {429, 500, 502, 503, 504}


class HttpError(RuntimeError):
    """The request failed after exhausting retries."""


class HttpFatalError(HttpError):
    """The request will never succeed as written (bad station, bad params)."""


class HttpClient:
    """One session, one throttle, reused across every chunk in a run."""

    def __init__(self, fetch: Fetch) -> None:
        self.fetch = fetch
        self._session = requests.Session()
        self._session.headers["User-Agent"] = (
            "weather-prediction-model/0.1 (research; contact via repo)"
        )
        self._last_request_at = 0.0

    def _throttle(self) -> None:
        gap = time.monotonic() - self._last_request_at
        wait = self.fetch.min_seconds_between_requests - gap
        if wait > 0:
            time.sleep(wait)
        self._last_request_at = time.monotonic()

    def get_with_retries(
        self,
        url: str,
        params: dict,
        label: str,
        validate: Callable[[str, str], str],
    ) -> str:
        cfg = self.fetch
        last_error: Exception | None = None

        for attempt in range(cfg.max_retries + 1):
            self._throttle()
            try:
                response = self._session.get(url, params=params, timeout=cfg.timeout_seconds)
            except requests.RequestException as exc:
                last_error = exc
                log.warning("%s: request failed (%s)", label, exc)
            else:
                if response.status_code == 200:
                    return validate(response.text, label)
                if response.status_code not in RETRYABLE_STATUS:
                    raise HttpFatalError(
                        f"{label}: HTTP {response.status_code} from IEM: "
                        f"{response.text[:200]!r}"
                    )
                last_error = HttpError(f"HTTP {response.status_code}")
                log.warning("%s: HTTP %s", label, response.status_code)

            if attempt < cfg.max_retries:
                delay = cfg.backoff_base_seconds * (2**attempt) + random.uniform(0, 1)
                log.info("%s: retrying in %.1fs (attempt %d)", label, delay, attempt + 1)
                time.sleep(delay)

        raise HttpError(f"{label}: giving up after {cfg.max_retries + 1} attempts") from last_error
