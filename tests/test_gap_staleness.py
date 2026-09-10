"""The merge_asof-into-a-gap defect class, tested against deliberate gaps.

docs/feature_engineering.md, defect 1: stage 1 omits absent bins, so before the
fix a row whose boundary fell inside a gap was `merge_asof`-matched to the last
bin that existed and inherited ITS trailing-window summary -- a window that had
ended hours or days earlier. `obs_bins_24h` is the numerator of the coverage
the decision-(c) cut filters on, so an overstated value there defeats the cut on
exactly the rows it exists to catch.

Defect 2: `cummax` returns NaN at NaN positions, so the running day max vanished
whenever the last visible bin was empty, even though earlier bins had been seen.

Production data does not reliably contain a trailing window that is *entirely*
empty, so these use synthetic input with the gap placed on purpose.
"""

from __future__ import annotations

import pandas as pd
import pytest

from wx.features import assemble
from wx.features import observed as obs
from synthetic import cutoffs_for, observed_series

# A clean stretch, then 6 whole days absent, then a clean stretch. A cutoff deep
# in the hole has a trailing 24h that is entirely empty.
ABSENT = ["2023-03-08", "2023-03-09", "2023-03-10", "2023-03-11", "2023-03-12", "2023-03-13"]
WINDOW = pd.Timedelta("24h")


@pytest.fixture
def holed():
    return observed_series("2023-03-01", 20, absent_days=ABSENT)


def _attach(series, cutoff_frame, cfg, fcfg):
    through = obs.visible_bound(cutoff_frame["cutoff"], cfg, fcfg).max()
    grid = obs.summarise_grid(series, cfg, fcfg, through=through)
    return obs.attach(cutoff_frame, series, grid, cfg, fcfg)


def _bins_in_trailing_window(series, cutoff, cfg, fcfg):
    """Independent count of populated bins in the row's trailing 24h."""
    vt = cutoff - fcfg.observation_lag_bins * pd.Timedelta(cfg.resample.bin)
    idx = series.index
    win = (idx > vt - WINDOW) & (idx <= vt)
    return int(series.loc[win, "tmpf_max"].notna().sum())


def test_empty_trailing_window_reports_empty_not_stale(holed, cfg, fcfg):
    rows = _attach(holed, cutoffs_for(["2023-03-11"], range(24), cfg), cfg, fcfg)
    assert (rows["obs_bins_24h"] == 0).all()
    assert (rows["obs_coverage_24h"] == 0.0).all()
    # never inherits the pre-gap day's numbers
    assert rows["obs_tmpf_max_24h"].isna().all()
    assert rows["obs_tmpf_mean_24h"].isna().all()
    assert rows["day_tmpf_max_so_far"].isna().all()


def test_partial_window_counts_only_real_bins(holed, cfg, fcfg):
    """A cutoff a few hours into the first clean day must match an independent
    recompute -- not inherit the pre-gap day, not read a full 48."""
    frame = cutoffs_for(["2023-03-14"], [3, 6, 9], cfg)
    rows = _attach(holed, frame, cfg, fcfg)
    for _, row in rows.iterrows():
        expected = _bins_in_trailing_window(holed, row["cutoff"], cfg, fcfg)
        assert row["obs_bins_24h"] == expected
        assert 0 < row["obs_bins_24h"] < 48


def test_coverage_cut_drops_the_gap_rows(holed, cfg, fcfg):
    rows = _attach(holed, cutoffs_for(["2023-03-11"], range(24), cfg), cfg, fcfg)
    assert len(assemble.apply_coverage_cut(rows, fcfg)) == 0


def test_running_max_survives_a_single_empty_trailing_bin(cfg, fcfg):
    """Defect 2: an empty last visible bin must not blank out a running max
    that earlier bins of the same day established."""
    # 14:00Z / 14:30Z == 09:00 / 09:30 local standard on day 2
    thin = ["2023-03-02 14:00", "2023-03-02 14:30"]
    series = observed_series("2023-03-01", 5, thin_bins=thin)
    rows = _attach(series, cutoffs_for(["2023-03-02"], [10], cfg), cfg, fcfg)
    row = rows.iloc[0]
    assert row["obs_visible_through"] in {pd.Timestamp(t, tz="UTC") for t in thin}
    assert pd.notna(row["day_tmpf_max_so_far"])
    assert row["day_bins_so_far"] > 0


def test_grid_completeness_assertion_is_live(cfg, fcfg):
    """attach() must raise when the grid does not span the cutoffs -- the guard
    that turns the silent defect into a build failure."""
    series = observed_series("2023-03-01", 5)
    frame = cutoffs_for(["2023-03-10"], [6], cfg)  # past the series
    grid = obs.summarise_grid(series, cfg, fcfg, through=series.index.max())
    with pytest.raises(AssertionError, match="not their own boundary|not complete"):
        obs.attach(frame, series, grid, cfg, fcfg)
