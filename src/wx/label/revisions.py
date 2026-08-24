"""Archiving the transmission a CORRECTED (CCA) CLI bulletin superseded.

The main pipeline (`cli_client.py` / `build.py`) reads IEM's `/json/cli.py`,
which already resolves to one settled record per station-day before this
project ever sees it -- so when a correction happens, `cache.py`'s raw cache
only ever holds whichever transmission was current at fetch time. That is NOT
a CLAUDE.md rule 5 violation: nothing is ever edited in place, and the cache
is a byte-faithful copy of what that endpoint returned. But it is a
completeness gap against the superseded transmission, one stage 2's raw layer
does not have (the MOS CSV endpoint it reads exposes full transmission
history directly, so both copies of a re-transmitted cycle land in raw
without extra effort).

This module closes that gap for the specific dates it applies to: it finds
every row whose `product` carries a `-CCA` suffix, fetches every transmission
of that bulletin from IEM's separate AFOS text archive (`afos_text.py`), and
caches them under `data/raw/label/<station>/cli/revisions/<local_day>.json` --
immutable, byte-faithful, exactly like every other raw file in this project.

Deliberately narrow: run for CCA-flagged dates only, never scanned across
every day on every build. One CCA in 1,094 days does not justify ~1,096 extra
API calls a run to go looking for others that were never observed.
"""

from __future__ import annotations

import json
import logging
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from ..config import Fetch
from .afos_text import AfosTextClient
from .cli_text import parse_local_day, parse_maximum_f
from .config import LabelConfig

log = logging.getLogger(__name__)

CORRECTION_SUFFIX = "-CCA"

# How many days after `local_day` a bulletin covering it might be entered.
# Normally +1 (median 1.35h after that day's local-standard midnight close,
# see docs/label_extraction.md); checked through +2 to cover the slowest
# timing outlier observed in this stage (31.7h late).
ENTERED_DAY_OFFSETS = (1, 2)


def flagged_rows(frame: pd.DataFrame) -> pd.DataFrame:
    """Rows whose bulletin id carries a correction suffix."""
    return frame[frame["product"].str.contains(CORRECTION_SUFFIX, regex=False)]


def cache_path(lcfg: LabelConfig, local_day: date) -> Path:
    return lcfg.raw_station_dir / "revisions" / f"{local_day.isoformat()}.json"


def read_cached(lcfg: LabelConfig, local_day: date) -> list[dict] | None:
    path = cache_path(lcfg, local_day)
    if not path.exists():
        return None
    return json.loads(path.read_text())


def archive_transmissions(lcfg: LabelConfig, fetch: Fetch, local_day: date) -> list[dict]:
    """All transmissions of the bulletin covering `local_day`, cached to disk.

    Returns the cached list with no network call if already on disk -- same
    idempotency contract as every other cache in this project.
    """
    cached = read_cached(lcfg, local_day)
    if cached is not None:
        return cached

    client = AfosTextClient(fetch)
    candidates: list[dict] = []
    for offset in ENTERED_DAY_OFFSETS:
        entered = local_day + timedelta(days=offset)
        candidates.extend(client.list_transmissions(lcfg.cli.pil, entered))

    transmissions = []
    for item in candidates:
        text = client.fetch_text(item["product_id"])
        if parse_local_day(text) != local_day:
            continue
        transmissions.append({
            "product_id": item["product_id"],
            "entered_utc": item["entered"],
            "maximum_f": parse_maximum_f(text),
            "text": text,
        })
    transmissions.sort(key=lambda t: t["entered_utc"])

    path = cache_path(lcfg, local_day)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(transmissions, indent=2))
    log.info("archived %d transmission(s) for %s -> %s", len(transmissions), local_day, path)
    return transmissions
