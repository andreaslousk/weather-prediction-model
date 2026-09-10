"""Build synthetic stage-1 observation series and stage-4 cutoff frames.

Used by the gap-staleness tests, which need deliberately-holed input that
production data does not reliably contain. Everything here mirrors the real
schemas (docs/data_extraction.md, docs/feature_engineering.md) closely enough
for the stage-4 observation code to run against it unchanged.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from wx.dayboundary import local_standard_index
from wx.features import triggers
from wx.features.utc import canonical, canonical_day

BIN = pd.Timedelta("30min")


def observed_series(start_day: str, n_days: int, *, absent_days=(), thin_bins=()) -> pd.DataFrame:
    """A 30-minute observed frame like stage 1's NYC_30min.parquet.

    `absent_days` are dropped entirely (stage 1 omits absent bins, it does not
    carry empty ones). `thin_bins` are kept but nulled, like an `n_obs < 5` bin.
    Indices are UTC; a synthetic diurnal curve keeps `tmpf_max` monotonic-ish
    within a day so "running max" has something to track.
    """
    start = pd.Timestamp(start_day, tz="UTC")
    idx = pd.date_range(start, start + pd.Timedelta(days=n_days) - BIN, freq=BIN)
    minute_of_day = (idx.hour * 60 + idx.minute).to_numpy()
    curve = 40.0 + 15.0 * np.sin((minute_of_day - 360) / 1440 * 2 * np.pi)
    frame = pd.DataFrame(
        {
            "tmpf_mean": np.round(curve, 3),
            "tmpf_max": np.round(curve + 0.5, 3),
            "n_obs": 30,
            "dwpf_mean": np.round(curve - 8, 3),
            "sknt_mean": 5.0,
            "pres1_mean": 29.9,
        },
        index=idx,
    )
    frame.index.name = "timestamp_utc"

    absent = {pd.Timestamp(d).date() for d in absent_days}
    keep = ~pd.Series(frame.index.date, index=frame.index).isin(absent).to_numpy()
    frame = frame[keep]

    thin = {pd.Timestamp(t, tz="UTC") for t in thin_bins}
    mask = frame.index.isin(thin)
    frame.loc[mask, ["tmpf_mean", "tmpf_max", "dwpf_mean", "sknt_mean", "pres1_mean"]] = np.nan
    frame.loc[mask, "n_obs"] = 2

    frame.index = canonical(frame.index)
    return frame


def cutoffs_for(local_days, hours, cfg) -> pd.DataFrame:
    """The trigger columns build_features would produce for these (day, hour) pairs.

    Mirrors `triggers.hourly_cutoffs` but for an explicit list, so a test can
    aim cutoffs straight at a gap.
    """
    rows = []
    for day in local_days:
        for hour in hours:
            rows.append({"local_day": pd.Timestamp(day), "hour_lst": hour})
    frame = pd.DataFrame(rows)
    wall = pd.DatetimeIndex(frame["local_day"]) + pd.to_timedelta(
        frame["hour_lst"].to_numpy(), unit="h")
    frame["cutoff"] = triggers.to_utc(pd.DatetimeIndex(wall), cfg)
    frame["local_day"] = canonical_day(frame["local_day"])
    frame["target_today"] = frame["local_day"]
    frame["target_tomorrow"] = canonical_day(frame["local_day"] + pd.Timedelta(days=1))
    frame["hours_into_today"] = frame["hour_lst"]
    frame["hours_until_tomorrow"] = 24 - frame["hour_lst"]
    return frame.sort_values("cutoff").reset_index(drop=True)


def local_day_of(utc_index, cfg) -> pd.DatetimeIndex:
    """Independent local-standard-day mapping for assertions."""
    return local_standard_index(utc_index, cfg.station).normalize()
