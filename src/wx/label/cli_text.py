"""Parsing raw NWS CLI bulletin text -- used only to reconcile a CORRECTED
(CCA) transmission against the one it superseded (see `revisions.py`).

Everything else in this stage reads IEM's already-parsed `/json/cli.py`
output. This module exists purely to answer "did the label value actually
change" when a correction is found, by reading two transmissions' raw text
directly. Deliberately narrow: it extracts exactly the two fields that
question needs, not a general CLI-text parser.
"""

from __future__ import annotations

import re
from datetime import date, datetime

_SUMMARY_FOR = re.compile(r"CLIMATE SUMMARY FOR (\w+ \d{1,2} \d{4})")
# Anchored to line start so this does not also match the unrelated
# "MAXIMUM TEMPERATURE (F)" line in the normals section further down.
_MAXIMUM = re.compile(r"^\s*MAXIMUM\s+(-?\d+|MM)\s", re.MULTILINE)


def parse_local_day(text: str) -> date | None:
    """The local day this bulletin's "...YESTERDAY" figures describe."""
    match = _SUMMARY_FOR.search(text)
    if not match:
        return None
    return datetime.strptime(match.group(1), "%B %d %Y").date()


def parse_maximum_f(text: str) -> int | None:
    """The MAXIMUM temperature line under TEMPERATURE (F). None if 'MM'."""
    match = _MAXIMUM.search(text)
    if not match or match.group(1) == "MM":
        return None
    return int(match.group(1))
