"""HTTP client for the IEM MOS/NBM download endpoint.

Endpoint (verified against the live service):

    https://mesonet.agron.iastate.edu/cgi-bin/request/mos.py
        ?station=KNYC&model=NBS&sts=...&ets=...&format=csv

Returns CSV in the response body. Every row is an AS-ISSUED forecast: it
carries the model run that produced it (`runtime`) and the time it is valid for
(`ftime`), so nothing here can have seen the outcome it predicts.
"""

from __future__ import annotations

import logging

from ..chunks import MonthChunk
from ..config import Fetch
from ..http import HttpClient, HttpFatalError
from .config import ForecastConfig

log = logging.getLogger(__name__)

_TIME_FMT = "%Y-%m-%dT%H:%MZ"


class NBMClient:
    """Params and body validation for the MOS endpoint, one model at a time."""

    def __init__(self, cfg: ForecastConfig, fetch: Fetch) -> None:
        self.cfg = cfg
        self._http = HttpClient(fetch)

    def params(self, chunk: MonthChunk, model: str) -> dict:
        return {
            "station": self.cfg.nbm.station_id,
            "model": model,
            "sts": chunk.start.strftime(_TIME_FMT),
            "ets": chunk.end.strftime(_TIME_FMT),
            "format": "csv",
        }

    def fetch_chunk(self, chunk: MonthChunk, model: str) -> str:
        return self._http.get_with_retries(
            self.cfg.nbm.base_url,
            self.params(chunk, model),
            f"{model} {chunk.label}",
            _validated_body,
        )


def _validated_body(text: str, label: str) -> str:
    """A header-only body is a real answer -- the archive has nothing here.

    That is different from a malformed one, and the two must not be conflated:
    an empty month is a coverage fact to report, a wrong shape is a bug.
    """
    if not text.lstrip().lower().startswith("runtime,"):
        raise HttpFatalError(f"{label}: expected MOS CSV, got {text[:200]!r}")
    return text
