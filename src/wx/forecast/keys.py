"""Forecast keying: issue time, target time, lead time, and the local day.

A forecast row is meaningless without knowing when it was made, so every row
carries all three of `issue_time`, `target_time` and `lead_hours`. None of them
is inferred from the others at read time.

The day boundary itself lives in `wx.dayboundary` -- it is a project-wide
concept that features and labels must share, not a forecast-stage detail. What
follows is only how a *forecast* maps onto it.

Verified against NBM's own `txn`, whose valid hours are 00Z (daytime max) and
12Z (overnight min): scoring the shortest-lead forecast against observed gives
MAE 1.90-2.06 degF at day offset 0, versus 5.44-6.06 degF at +/-1 day. So

    a `txn` valid at 00Z on day D+1 is the maximum for local day D.

The offset is settled. What the data could *not* settle is standard time vs the
IANA zone: all four candidate windows scored within 0.17 degF of each other, and
on the seven 2025 days where they disagree the mean absolute error was 4.000
degF against both, identically. Forecast error swamps the one-hour difference.
That question is answered by the NWS convention, not by measurement -- which is
exactly why the offset is an explicit config value with a load-time check.
"""

from __future__ import annotations

import pandas as pd

from ..config import Station
from ..dayboundary import local_standard_day

# NBM `txn` carries the max at this valid hour and the min at the other.
TXN_MAX_HOUR_UTC = 0
TXN_MIN_HOUR_UTC = 12


def target_local_day(ftime: pd.Series, station: Station) -> pd.Series:
    """The local standard-time day a forecast valid at `ftime` describes.

    For a `txn` valid at 00Z this is the previous local day -- 00Z lands at
    19:00 local standard time on the day whose maximum is being reported, so
    the plain local-day mapping already returns that day. No offset correction
    is applied here; the -1 day relationship is a property of 00Z sitting in
    the evening of the local day, not a fudge.
    """
    return local_standard_day(ftime, station)


def add_keys(frame: pd.DataFrame, station: Station, model: str) -> pd.DataFrame:
    """Attach the full key to a raw NBM frame. No values are altered."""
    out = frame.copy()
    out["model"] = model
    # NBM is a deterministic product with a stated spread (`tsd`/`xnd`) rather
    # than an ensemble. The column exists so the key stays stable if a genuine
    # member-level source is ever added; it is constant today by construction.
    out["member"] = "det"
    out["issue_time"] = out["runtime"]
    out["target_time"] = out["ftime"]
    out["lead_hours"] = (out.ftime - out.runtime).dt.total_seconds() / 3600.0
    out["target_local_day"] = target_local_day(out["ftime"], station)
    out["txn_kind"] = pd.Series(
        pd.NA, index=out.index, dtype="string"
    ).mask(out.ftime.dt.hour == TXN_MAX_HOUR_UTC, "max").mask(
        out.ftime.dt.hour == TXN_MIN_HOUR_UTC, "min"
    )
    out.loc[out.txn.isna(), "txn_kind"] = pd.NA
    return out


KEY_COLUMNS = ("issue_time", "target_time", "lead_hours", "model", "member")
