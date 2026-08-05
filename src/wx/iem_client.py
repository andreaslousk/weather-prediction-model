"""HTTP client for the IEM 1-minute ASOS download endpoint.

Endpoint (verified against the live service):

    https://mesonet.agron.iastate.edu/cgi-bin/request/asos1min.py
        ?station=NYC&vars=tmpf&vars=dwpf&sts=...&ets=...
        &sample=1min&what=download&tz=UTC&gis=no&delim=comma

It answers with CSV in the response body -- no HTML, no scraping.
"""

from __future__ import annotations

import logging
import random
import time
from datetime import datetime

import requests

from .chunks import MonthChunk
from .config import Config

log = logging.getLogger(__name__)

# Status codes worth trying again; anything else is a client-side mistake.
RETRYABLE_STATUS = {429, 500, 502, 503, 504}
_TIME_FMT = "%Y-%m-%dT%H:%MZ"


class IEMError(RuntimeError):
    """The request failed after exhausting retries."""


class IEMFatalError(IEMError):
    """The request will never succeed as written (bad station, bad params)."""


class IEMClient:
    """One session, one throttle, reused across every chunk in a run."""

    def __init__(self, cfg: Config) -> None:
        self.cfg = cfg
        self._session = requests.Session()
        self._session.headers["User-Agent"] = (
            "weather-prediction-model/0.1 (research; contact via repo)"
        )
        self._last_request_at = 0.0

    def params(self, start: datetime, end: datetime) -> dict:
        return {
            "station": self.cfg.station.network_id,
            "vars": list(self.cfg.variables),
            "sts": start.strftime(_TIME_FMT),
            "ets": end.strftime(_TIME_FMT),
            "sample": "1min",
            "what": "download",
            "tz": "UTC",
            "gis": "no",
            "delim": "comma",
        }

    def fetch_chunk(self, chunk: MonthChunk) -> str:
        """Return raw CSV text for one month, retrying transient failures."""
        return self._get_with_retries(self.params(chunk.start, chunk.end), chunk.label)

    def _throttle(self) -> None:
        gap = time.monotonic() - self._last_request_at
        wait = self.cfg.fetch.min_seconds_between_requests - gap
        if wait > 0:
            time.sleep(wait)
        self._last_request_at = time.monotonic()

    def _get_with_retries(self, params: dict, label: str) -> str:
        cfg = self.cfg.fetch
        last_error: Exception | None = None

        for attempt in range(cfg.max_retries + 1):
            self._throttle()
            try:
                response = self._session.get(
                    cfg.base_url, params=params, timeout=cfg.timeout_seconds
                )
            except requests.RequestException as exc:
                last_error = exc
                log.warning("%s: request failed (%s)", label, exc)
            else:
                if response.status_code == 200:
                    return _validated_body(response.text, label)
                if response.status_code not in RETRYABLE_STATUS:
                    raise IEMFatalError(
                        f"{label}: HTTP {response.status_code} from IEM: "
                        f"{response.text[:200]!r}"
                    )
                last_error = IEMError(f"HTTP {response.status_code}")
                log.warning("%s: HTTP %s", label, response.status_code)

            if attempt < cfg.max_retries:
                delay = cfg.backoff_base_seconds * (2**attempt) + random.uniform(0, 1)
                log.info("%s: retrying in %.1fs (attempt %d)", label, delay, attempt + 1)
                time.sleep(delay)

        raise IEMError(f"{label}: giving up after {cfg.max_retries + 1} attempts") from last_error


def _validated_body(text: str, label: str) -> str:
    """IEM reports some errors as a plain 200 with a prose body, not CSV."""
    if not text.lstrip().lower().startswith("station,"):
        raise IEMFatalError(f"{label}: expected CSV, got {text[:200]!r}")
    return text
