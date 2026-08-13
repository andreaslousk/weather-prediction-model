"""MOS CSV text -> typed frame. No value is edited, dropped, or filled here.

Every column the service returns is kept, including ones this stage has no use
for: the raw layer is meant to be replayable into a different derived layer
later, and a column discarded at parse time is a re-download.

`runtime` and `ftime` are UTC -- the service's cycle hours (01/07/13/19) match
the archived NBM run hours, and no local-time interpretation happens here.
"""

from __future__ import annotations

from io import StringIO

import pandas as pd

TIME_COLUMNS = ("runtime", "ftime")


def parse_mos_csv(text: str) -> pd.DataFrame:
    frame = pd.read_csv(StringIO(text))
    for column in TIME_COLUMNS:
        if column not in frame.columns:
            raise ValueError(f"MOS response is missing required column {column!r}")
        frame[column] = pd.to_datetime(frame[column], utc=True)
    return frame


def empty_frame() -> pd.DataFrame:
    """Shape returned for a month the archive has nothing for."""
    return pd.DataFrame({c: pd.Series(dtype="datetime64[us, UTC]") for c in TIME_COLUMNS})
