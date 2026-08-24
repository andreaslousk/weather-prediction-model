"""HTTP access to IEM's raw NWS-text (AFOS) archive.

Used only by `revisions.py`, to look at every transmission of a bulletin when
a CORRECTED (CCA) one is found by the main pipeline. The `/json/cli.py`
endpoint the rest of this stage reads (`cli_client.py`) already resolves to
one settled value per station-day and does not expose transmission history --
this is a separate, narrower client against a separate IEM endpoint, used
only to fill that specific gap.
"""

from __future__ import annotations

import json
from datetime import date

from ..config import Fetch
from ..http import HttpClient, HttpFatalError

LIST_URL = "https://mesonet.agron.iastate.edu/api/1/nws/afos/list.json"
TEXT_URL = "https://mesonet.agron.iastate.edu/api/1/nwstext/{product_id}"


class AfosTextClient:
    def __init__(self, fetch: Fetch) -> None:
        self._http = HttpClient(fetch)

    def list_transmissions(self, pil: str, entered: date) -> list[dict]:
        """Every bulletin filed under `pil` and entered into AFOS on `entered`."""
        text = self._http.get_with_retries(
            LIST_URL,
            {"pil": pil, "date": entered.isoformat()},
            f"afos-list {pil} {entered}",
            _validated_list_body,
        )
        return json.loads(text)["data"]

    def fetch_text(self, product_id: str) -> str:
        return self._http.get_with_retries(
            TEXT_URL.format(product_id=product_id),
            {},
            f"afos-text {product_id}",
            _validated_text_body,
        )


def _validated_list_body(text: str, label: str) -> str:
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise HttpFatalError(f"{label}: expected JSON, got {text[:200]!r}") from exc
    if "data" not in payload:
        raise HttpFatalError(f"{label}: JSON has no 'data' key: {text[:200]!r}")
    return text


def _validated_text_body(text: str, label: str) -> str:
    if not text.strip():
        raise HttpFatalError(f"{label}: empty body")
    return text
