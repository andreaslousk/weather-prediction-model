"""One canonical UTC dtype for this stage.

`datetime64[us, UTC]` is the project's timestamp resolution (stage 1 fixed it;
see docs/data_extraction.md). But the dtype STRING is not the whole dtype: a
parquet round-trip comes back carrying `pytz.UTC` as the zone object, while
`tz_localize("UTC")` produces `datetime.timezone.utc`. The two print
identically, compare unequal, and make `merge_asof` refuse the join with
"incompatible merge keys ... must be the same type" -- which is a confusing
error for what is really a provenance difference, not a data difference.

Every timestamp entering this stage goes through `canonical` so the joins that
enforce causality cannot fail for a reason that has nothing to do with time.
"""

from __future__ import annotations

import pandas as pd

DTYPE = "datetime64[us, UTC]"
# Local-standard DAY columns are naive dates, and they have the same problem for
# a second reason: stage 2's parquet round-trips them as `datetime64[s]` while
# `pd.date_range` produces `datetime64[ns]`. They are equal values in different
# resolutions, and `merge_asof` rejects the join rather than coercing -- so the
# day keys are pinned too, not just the instants.
DAY_DTYPE = "datetime64[us]"


def canonical(values):
    """Coerce a Series, Index or DatetimeIndex to the canonical UTC dtype."""
    return values.astype(DTYPE)


def canonical_day(values):
    """Coerce a naive local-standard day Series or Index to one resolution."""
    return values.astype(DAY_DTYPE)


def canonical_frame(frame: pd.DataFrame, columns=(), day_columns=()) -> pd.DataFrame:
    """Same, for named timestamp and local-day columns of a frame."""
    out = frame.copy()
    for column in columns:
        if column in out.columns:
            out[column] = canonical(out[column])
    for column in day_columns:
        if column in out.columns:
            out[column] = canonical_day(out[column])
    return out
