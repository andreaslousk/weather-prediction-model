"""CLI JSON text -> the list of per-day records it carries. No value is
edited, dropped, or filled here -- this only unwraps the `results` envelope.

Unlike stages 1-2, the raw cache for this stage stores the response body
itself (see `cache.py`), not a parquet frame. Several CLI fields legitimately
mix numbers with the sentinel strings `"M"` (missing) and `"T"` (trace) in the
same column (e.g. `precip_jun1`), which parquet cannot hold in one typed
column without lossy coercion. Caching the literal JSON keeps the raw layer a
byte-faithful copy of what the service returned; typed coercion happens only
for the fields `build.py` actually promotes to the derived table.
"""

from __future__ import annotations

import json
from typing import Any


def parse_cli_json(text: str) -> list[dict[str, Any]]:
    """Return the per-day records from one year's response, unedited."""
    payload = json.loads(text)
    return payload["results"]
