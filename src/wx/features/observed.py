"""Observed-side features, aggregated over a model's causal window.

`tmpf_max` IS A FEATURE HERE, and that is deliberate and allowed. CLAUDE.md
rule 1 bans it as a *target*, never as an input -- the label is the CLI daily
max and comes from `wx.label`, never from anything in this module. Nothing here
produces a column that is used as `y`.

Nothing is filled. A day with no populated bins yields NaN aggregates and a
`coverage_frac` of 0.0, both of which survive into the output and get reported.
"""

from __future__ import annotations

import pandas as pd

from ..config import Config
from ..dayboundary import local_standard_day

BINS_PER_DAY = 48  # 30-minute bins; stage 1's resample.bin


def _local_hour(times: pd.Series, cfg: Config) -> pd.Series:
    shifted = (times + pd.Timedelta(cfg.station.standard_offset)).dt.tz_localize(None)
    return shifted.dt.hour + shifted.dt.minute / 60.0


def prepare(obs: pd.DataFrame, cfg: Config) -> pd.DataFrame:
    """Attach the local standard day and hour once, for every later aggregation."""
    out = obs.copy()
    out["local_day"] = local_standard_day(out["timestamp_utc"], cfg.station)
    out["local_hour"] = _local_hour(out["timestamp_utc"], cfg)
    return out


def _aggregate(frame: pd.DataFrame, denominator: int, peak: tuple[int, int],
               prefix: str) -> pd.DataFrame:
    """Summarise one group of bins into the observed feature block."""
    grouped = frame.groupby("local_day")
    out = pd.DataFrame({
        f"{prefix}_tmax": grouped["tmpf_max"].max(),
        f"{prefix}_tmin": grouped["tmpf_mean"].min(),
        f"{prefix}_tmean": grouped["tmpf_mean"].mean(),
        f"{prefix}_dwpf_mean": grouped["dwpf_mean"].mean(),
        f"{prefix}_sknt_mean": grouped["sknt_mean"].mean(),
        f"{prefix}_pres1_mean": grouped["pres1_mean"].mean(),
        f"{prefix}_n_bins": grouped["tmpf_mean"].count(),
    })
    out[f"{prefix}_coverage_frac"] = out[f"{prefix}_n_bins"] / denominator

    # Afternoon coverage is reported but never used as the threshold: a day can
    # have all 20 peak bins and still miss its true maximum overnight. Measured:
    # 2023-01-26 had 20/20 peak bins, observed max 45 degF, CLI max 57 degF.
    peak_bins = frame[(frame.local_hour >= peak[0]) & (frame.local_hour < peak[1])]
    out[f"{prefix}_peak_n_bins"] = peak_bins.groupby("local_day")["tmpf_mean"].count()
    out[f"{prefix}_peak_n_bins"] = out[f"{prefix}_peak_n_bins"].fillna(0).astype(int)

    # The last temperature actually seen in the window -- the model's most
    # recent real observation, distinct from the window mean.
    seen = frame[frame.tmpf_mean.notna()].sort_values("timestamp_utc")
    out[f"{prefix}_t_last"] = seen.groupby("local_day")["tmpf_mean"].last()
    return out


def daily(obs: pd.DataFrame, cfg: Config, peak: tuple[int, int]) -> pd.DataFrame:
    """Whole-local-day aggregates, one row per day. Used for the lag features.

    A whole-day aggregate is legal as a *lagged* input for both models: day D-1
    closes at exactly the day-before model's cutoff, and bins are left-closed,
    so D-1's last bin (D 04:30Z) is strictly before it. `validate` asserts this
    rather than leaving it as a comment.
    """
    return _aggregate(obs, BINS_PER_DAY, peak, prefix="day")


def partial(obs: pd.DataFrame, cfg: Config, peak: tuple[int, int],
            cutoff_hour: int) -> pd.DataFrame:
    """Day D's own bins strictly before an intraday cutoff. Day-of model only.

    The denominator is the number of bins the window *could* hold, not 48, so
    `coverage_frac` means the same thing here as it does for a whole day and the
    gate (c) threshold applies unchanged to both.
    """
    window = obs[obs.local_hour < cutoff_hour]
    denominator = int(cutoff_hour * BINS_PER_DAY / 24)
    return _aggregate(window, denominator, peak, prefix="today")


def lags(daily_frame: pd.DataFrame, days: pd.DatetimeIndex,
         lag_days) -> pd.DataFrame:
    """Reindex the daily aggregates onto lag-N columns for every target day.

    Reindexing on an explicit shifted date rather than `.shift(n)` on purpose:
    a shift silently walks past a calendar gap, whereas a date lookup that finds
    nothing yields NaN, which is the honest answer for a missing day.
    """
    out = pd.DataFrame(index=days)
    out.index.name = "local_day"
    for lag in lag_days:
        wanted = days - pd.Timedelta(days=lag)
        block = daily_frame.reindex(wanted)
        block.index = days
        out = out.join(block.add_prefix(f"lag{lag}_").rename(
            columns=lambda c: c.replace("_day_", "_")))
    return out
