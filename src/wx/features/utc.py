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


def canonical(values):
    """Coerce a Series, Index or DatetimeIndex to the canonical UTC dtype."""
    return values.astype(DTYPE)


def canonical_frame(frame: pd.DataFrame, columns) -> pd.DataFrame:
    """Same, for named timestamp columns of a frame."""
    out = frame.copy()
    for column in columns:
        if column in out.columns:
            out[column] = canonical(out[column])
    return out
