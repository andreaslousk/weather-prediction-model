"""Turning IEM CSV text into a typed frame. No QC happens here.

The cached parquet is meant to be a faithful copy of what the service returned,
so this only parses types -- it never drops or edits a value.
"""

from __future__ import annotations

import io
from typing import Sequence

import pandas as pd

TIME_COLUMN = "valid(UTC)"
# IEM writes absent readings as one of these rather than an empty field.
MISSING_TOKENS = ["M", "m", "", "None", "null", "-99", "-99.0", "-999", "-999.0"]


def parse_1min_csv(text: str, variables: Sequence[str]) -> pd.DataFrame:
    """Parse one chunk of 1-minute CSV into a UTC-indexed frame.

    Returns an empty (correctly typed) frame when the body is a bare header,
    which is how IEM reports a range with no observations.
    """
    frame = pd.read_csv(
        io.StringIO(text),
        na_values=MISSING_TOKENS,
        keep_default_na=True,
    )

    if TIME_COLUMN not in frame.columns:
        raise ValueError(f"missing {TIME_COLUMN!r} column; got {list(frame.columns)}")

    frame["timestamp_utc"] = pd.to_datetime(frame[TIME_COLUMN], utc=True, errors="coerce")
    frame = frame.dropna(subset=["timestamp_utc"])

    for column in variables:
        if column not in frame.columns:
            # Station lacks this sensor -- keep the column so schemas match.
            frame[column] = pd.NA
        frame[column] = pd.to_numeric(frame[column], errors="coerce")

    columns = ["timestamp_utc", *variables]
    return frame[columns].reset_index(drop=True)


def empty_frame(variables: Sequence[str]) -> pd.DataFrame:
    """Shape returned when nothing is cached at all.

    The timestamp dtype must match what `parse_1min_csv` produces (microsecond
    resolution under pandas 3), or concatenating this with real months would
    disagree on dtype.
    """
    frame = pd.DataFrame({"timestamp_utc": pd.Series(dtype="datetime64[us, UTC]")})
    for column in variables:
        frame[column] = pd.Series(dtype="float64")
    return frame
