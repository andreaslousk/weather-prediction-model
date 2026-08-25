"""Observation features, evaluated as of an arbitrary cutoff instant.

Built in two passes so the causal boundary stays in one place:

  1. Summarise stage 1's 30-minute grid ONCE, per bin label -- trailing
     windows, the within-day running max, and the trailing-24h bin count.
  2. For each cutoff, `merge_asof` backward onto the newest bin label that is
     knowable at that cutoff (`availability.observation_cutoff`).

Pass 2 is the only place a cutoff meets the data, and it can only ever look
backward, which is what keeps CLAUDE.md rule 4 mechanical rather than a
property every feature function has to re-earn.

`tmpf_max` is used here as a FEATURE and only as a feature -- the running max,
the trailing max, the day-so-far max. CLAUDE.md rule 1: it is never the target,
and this stage never uses it as a truncation bound either (the third use that
docs/STATE.md warns the spike-filter rationale does not cover).
"""

from __future__ import annotations

import pandas as pd

from ..config import Config
from ..dayboundary import local_standard_index
from .availability import observation_cutoff
from .config import FeaturesConfig

# Bins in the coverage window. 24h of 30-minute bins; asserted against config
# rather than hardcoded so a changed bin size cannot silently mis-scale it.
COVERAGE_WINDOW_HOURS = 24

LAST_VALUE_COLUMNS = {
    "tmpf_mean": "obs_tmpf_f",
    "dwpf_mean": "obs_dwpf_f",
    "sknt_mean": "obs_sknt_kt",
    "pres1_mean": "obs_pres1_inhg",
}


def summarise_grid(observed: pd.DataFrame, cfg: Config, fcfg: FeaturesConfig) -> pd.DataFrame:
    """Per-bin summaries of everything up to and including that bin."""
    grid = observed.sort_index()
    bin_local_day = local_standard_index(grid.index, cfg.station).normalize()
    out = pd.DataFrame(index=grid.index)
    out["bin_local_day"] = bin_local_day

    for hours in fcfg.trailing_window_hours:
        window = f"{hours}h"
        out[f"obs_tmpf_max_{hours}h"] = (
            grid["tmpf_max"].rolling(window, closed="right", min_periods=1).max()
        )
        out[f"obs_tmpf_mean_{hours}h"] = (
            grid["tmpf_mean"].rolling(window, closed="right", min_periods=1).mean()
        )
        # NOTE: the matching `obs_tmpf_trend_{hours}h` is NOT computed here.
        # It is the last KNOWN reading minus this mean, and the last known
        # reading is only resolved once a cutoff is matched to a bin -- see
        # `attach`. Computing it on the grid instead would null it out on
        # every row whose matched bin happens to be an empty one.

    populated = grid["tmpf_max"].notna()
    out["obs_bins_24h"] = (
        populated.rolling(f"{COVERAGE_WINDOW_HOURS}h", closed="right").sum()
    )
    # Running picture of the bin's OWN local-standard day, from its midnight.
    #
    # The `ffill` is NOT filling a missing observation (CLAUDE.md rule 7). A
    # running max is "the highest value seen today so far", and an empty bin
    # contributes nothing to it -- the max is unchanged, not unknown. But
    # `cummax` returns NaN at every position whose own value is NaN, so
    # without this the running max vanishes whenever the last bin before a
    # cutoff happens to be an empty one, while `day_bins_so_far` still
    # correctly reports the bins already seen. Measured before the fix: the
    # running max was null despite bins having been seen on 11.1% of day-of
    # rows -- the single most important feature for that regime. The ffill is
    # bounded within the day by the groupby, so nothing crosses midnight.
    by_day = grid.groupby(bin_local_day)
    out["day_tmpf_max_so_far"] = by_day["tmpf_max"].cummax().groupby(bin_local_day).ffill()
    out["day_tmpf_min_so_far"] = by_day["tmpf_max"].cummin().groupby(bin_local_day).ffill()
    out["day_bins_so_far"] = by_day["tmpf_max"].transform(lambda s: s.notna().cumsum())
    return out


def completed_day_max(observed: pd.DataFrame, cfg: Config) -> pd.DataFrame:
    """Each local-standard day's finished observed max and populated-bin count.

    Safe to attach to any cutoff inside the FOLLOWING local day: that day's
    last bin is stamped 23:30 LST and closes at 00:00 LST, so it is knowable
    at every cutoff from midnight onward. Not safe for the cutoff's own day --
    that is what `day_tmpf_max_so_far` is for.
    """
    day = local_standard_index(observed.index, cfg.station).normalize()
    grouped = observed.groupby(day)["tmpf_max"]
    return pd.DataFrame({
        "prev_day_tmpf_max": grouped.max(),
        "prev_day_bins": grouped.apply(lambda s: s.notna().sum()),
    })


def attach(cutoffs: pd.DataFrame, observed: pd.DataFrame, grid: pd.DataFrame,
           cfg: Config, fcfg: FeaturesConfig) -> pd.DataFrame:
    """Join the grid summaries onto each cutoff, backward-looking only."""
    rows = cutoffs.copy()
    rows["obs_visible_through"] = observation_cutoff(
        rows["cutoff"], cfg, fcfg.observation_lag_bins
    )
    rows = rows.sort_values("obs_visible_through")

    summaries = grid.reset_index().rename(columns={grid.index.name or "index": "bin"})
    summaries = summaries.rename(columns={summaries.columns[0]: "bin"}).sort_values("bin")
    rows = pd.merge_asof(rows, summaries, left_on="obs_visible_through",
                         right_on="bin", direction="backward")

    populated = observed[observed["tmpf_max"].notna()][list(LAST_VALUE_COLUMNS)]
    populated = populated.rename(columns=LAST_VALUE_COLUMNS).reset_index()
    populated = populated.rename(columns={populated.columns[0]: "obs_bin"}).sort_values("obs_bin")
    rows = pd.merge_asof(rows, populated, left_on="obs_visible_through",
                         right_on="obs_bin", direction="backward")

    bin_width = pd.Timedelta(cfg.resample.bin)
    rows["obs_age_h"] = (rows["cutoff"] - (rows["obs_bin"] + bin_width)) / pd.Timedelta("1h")

    # A day-so-far summary only applies when the matched bin is in the same
    # local day as the row. At a midnight cutoff the newest visible bin is
    # 23:30 of the previous day, so nothing of the row's own day is known yet
    # -- null, never carried forward from the day before (CLAUDE.md rule 7).
    stale_day = rows["bin_local_day"] != rows["run_local_day"]
    for column in ("day_tmpf_max_so_far", "day_tmpf_min_so_far", "day_bins_so_far"):
        rows.loc[stale_day, column] = pd.NA
    rows["day_bins_so_far"] = rows["day_bins_so_far"].astype("Float64").fillna(0).astype("Int64")

    completed = completed_day_max(observed, cfg)
    prev_day = rows["run_local_day"] - pd.Timedelta(days=1)
    rows["prev_day_tmpf_max"] = prev_day.map(completed["prev_day_tmpf_max"])
    rows["prev_day_bins"] = prev_day.map(completed["prev_day_bins"]).astype("Float64")

    # Departure of the LAST KNOWN reading from each trailing mean. Deliberately
    # not a point-to-point difference against the bin one window back: that
    # needs one specific past bin to exist, so its null rate tracked the SHAPE
    # of a gap rather than how much data was missing (measured at 60% null in
    # the 65-75% coverage band against 24% in the better-covered 75-90% band).
    # Deliberately not the matched bin's own value either, which is null
    # whenever the cutoff lands just after a gap -- that nulled the trend on
    # 14.5% of day-of rows despite a known reading being in hand. Both terms
    # are at or before the row's boundary, so it still never reaches forward,
    # and `obs_age_h` records how stale the reading is.
    for hours in fcfg.trailing_window_hours:
        rows[f"obs_tmpf_trend_{hours}h"] = (
            rows["obs_tmpf_f"] - rows[f"obs_tmpf_mean_{hours}h"]
        )

    bins_per_window = int(COVERAGE_WINDOW_HOURS * 3600 / bin_width.total_seconds())
    rows["obs_bins_24h"] = rows["obs_bins_24h"].fillna(0).astype(int)
    rows["obs_coverage_24h"] = rows["obs_bins_24h"] / bins_per_window
    return rows.drop(columns=["bin", "bin_local_day"])
