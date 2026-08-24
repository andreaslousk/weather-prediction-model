"""HTTP client for the IEM CLI (NWS Daily Climate Report) JSON endpoint.

Endpoint (verified against the live service):

    https://mesonet.agron.iastate.edu/json/cli.py?station=KNYC&year=2023

Returns one JSON record per calendar day for the station, parsed by IEM from
the actual archived `CLINYC` text bulletins (WFO OKX). This is the officially
published Daily Climate Report -- the source CLAUDE.md rule 1 requires for the
label, not a value this project computes or a third party's own
resummarization of raw observations. See docs/label_extraction.md for the
Gate 0 comparison against GHCN-Daily TMAX, which is exactly that and was
rejected for it.
"""

from __future__ import annotations

import json
import logging

from ..config import Fetch
from ..http import HttpClient, HttpFatalError
from .config import LabelConfig
from .year_chunks import YearChunk

log = logging.getLogger(__name__)


class CLIClient:
    """Params and body validation for the CLI JSON endpoint, one year at a time."""

    def __init__(self, cfg: LabelConfig, fetch: Fetch) -> None:
        self.cfg = cfg
        self._http = HttpClient(fetch)

    def params(self, chunk: YearChunk) -> dict:
        return {"station": self.cfg.cli.station_id, "year": chunk.year}

    def fetch_chunk(self, chunk: YearChunk) -> str:
        return self._http.get_with_retries(
            self.cfg.cli.base_url,
            self.params(chunk),
            chunk.label,
            _validated_body,
        )


def _validated_body(text: str, label: str) -> str:
    """A 200 with a non-JSON or shapeless body is not a real answer."""
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise HttpFatalError(f"{label}: expected JSON, got {text[:200]!r}") from exc
    if not isinstance(payload, dict) or "results" not in payload:
        raise HttpFatalError(f"{label}: JSON has no 'results' key: {text[:200]!r}")
    return text
