"""HTTP client for the IEM 1-minute ASOS download endpoint.

Endpoint (verified against the live service):

    https://mesonet.agron.iastate.edu/cgi-bin/request/asos1min.py
        ?station=NYC&vars=tmpf&vars=dwpf&sts=...&ets=...
        &sample=1min&what=download&tz=UTC&gis=no&delim=comma

It answers with CSV in the response body -- no HTML, no scraping.

Transport (session, throttle, retry/backoff) lives in `http.py` and is shared
with the forecast clients; this module holds only what is specific to the
1-minute endpoint.
"""

from __future__ import annotations

import logging
from datetime import datetime

from .chunks import MonthChunk
from .config import Config
from .http import HttpClient, HttpError, HttpFatalError

log = logging.getLogger(__name__)

_TIME_FMT = "%Y-%m-%dT%H:%MZ"

# Kept as names for callers that predate the http.py split.
IEMError = HttpError
IEMFatalError = HttpFatalError


class IEMClient:
    """Params and body validation for the 1-minute endpoint."""

    def __init__(self, cfg: Config) -> None:
        self.cfg = cfg
        self._http = HttpClient(cfg.fetch)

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
        return self._http.get_with_retries(
            self.cfg.fetch.base_url,
            self.params(chunk.start, chunk.end),
            chunk.label,
            _validated_body,
        )


def _validated_body(text: str, label: str) -> str:
    """IEM reports some errors as a plain 200 with a prose body, not CSV."""
    if not text.lstrip().lower().startswith("station,"):
        raise IEMFatalError(f"{label}: expected CSV, got {text[:200]!r}")
    return text
