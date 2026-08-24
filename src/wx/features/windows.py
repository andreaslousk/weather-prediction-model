"""Causal cutoffs. The one place a model's information horizon is computed.

RULE 4 LIVES HERE. Every feature in this stage is aggregated over a window that
ends strictly before a cutoff instant, and every cutoff instant comes from
`cutoff_instant` below. If a feature needs a different window, widen it here so
the causality argument stays in one readable place -- do not re-derive the
arithmetic at the call site, for the same reason `wx.dayboundary` exists.

WHY STRICTLY BEFORE. Bins are left-closed and left-labelled (stage 1), so the
bin stamped exactly at the cutoff covers [cutoff, cutoff + 30min) -- it is the
first bin of the future, not the last of the past. `< cutoff` is therefore the
correct comparison and `<=` would leak thirty minutes. The same holds for a
forecast: a run issued exactly at the cutoff is not yet in hand.
"""

from __future__ import annotations

import pandas as pd

from ..config import Station

# The two models this stage builds. Named here so a typo becomes an error at
# the boundary rather than an empty filter somewhere deep in the build.
DAY_BEFORE = "day_before"
DAY_OF = "day_of"
MODELS = (DAY_BEFORE, DAY_OF)


def cutoff_instant(local_day: pd.Series, station: Station,
                   local_hour: int) -> pd.Series:
    """The UTC instant at `local_hour` local standard time on `local_day`.

    The exact inverse of `wx.dayboundary.local_standard_day`, which maps UTC to
    a local standard day by adding the (negative) offset and normalising. Going
    back the other way subtracts it. The offset is -5 for America/New_York, so
    local midnight on day D is D 05:00Z -- and getting the sign backwards would
    put the cutoff ten hours out while still producing a plausible table, which
    is precisely why this arithmetic is written once, here.
    """
    naive = local_day + pd.Timedelta(hours=local_hour)
    return (naive - pd.Timedelta(station.standard_offset)).dt.tz_localize("UTC")


def cutoffs(days: pd.DatetimeIndex, station: Station, model: str,
            day_of_local_hour: int) -> pd.Series:
    """Cutoff instants for every target day, for one model.

    The day-before model's cutoff is local hour 0 of day D -- the instant day D
    opens -- so day D contributes nothing to it. The day-of model's cutoff is an
    intraday hour of day D, so day D contributes its bins up to that hour.
    """
    if model not in MODELS:
        raise ValueError(f"unknown model {model!r}; expected one of {MODELS}")
    hour = 0 if model == DAY_BEFORE else day_of_local_hour
    return cutoff_instant(pd.Series(days, index=days), station, hour)


def before(times: pd.Series, cutoff: "pd.Series | pd.Timestamp") -> pd.Series:
    """Rows strictly before a cutoff. The single comparison this stage trusts.

    Trivial by design. It exists so every causal filter in the stage reads as one
    named thing that can be grepped for and reviewed in one place, rather than as
    a bare `<` that a later edit could turn into a `<=` without anyone noticing.
    """
    return times < cutoff
