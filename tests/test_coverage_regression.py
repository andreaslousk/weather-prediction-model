"""Standing regression guard for decision (c): the null-rate knee and the
hour-neutrality of the >=50% cut.

docs/feature_engineering.md#gate-c: 50% is "where the evidence stops
improving" -- below it `prev_day_tmpf_max` is null on a large share of rows,
just above it ~2%, flat thereafter -- and the cut is hour-neutral (retention
skew ~+0.0%), so it does not strip the hours in which the daily maximum
actually occurs. A future change that reintroduces skew or miscounts coverage
should fail here rather than pass silently.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

BANDS = [-0.001, 0.001, 0.25, 0.50, 0.65, 0.75, 0.90, 1.001]
NAMES = ["0%", "1-25%", "25-50%", "50-65%", "65-75%", "75-90%", "90-100%"]


def _null_by_band(frame, target):
    labelled = frame[frame[f"tmax_f_{target}"].notna()].copy()
    band = pd.cut(labelled["obs_coverage_24h"], BANDS, labels=NAMES)
    return labelled.groupby(band, observed=False).agg(
        rows=("cutoff", "size"),
        prev_day_null=("prev_day_tmpf_max", lambda s: s.isna().mean()),
        max24_null=("obs_tmpf_max_24h", lambda s: s.isna().mean()),
    )


@pytest.mark.parametrize("target", ["today", "tomorrow"])
def test_null_rate_knee_is_at_fifty_percent(built, target):
    frame, _ = built
    table = _null_by_band(frame, target)
    # 24h max: entirely null with no coverage, entirely present with any.
    assert table.loc["0%", "max24_null"] == 1.0
    assert (table.loc[NAMES[1:], "max24_null"] == 0.0).all()
    # prev-day max: high below the knee, low and flat at/above it.
    assert table.loc["25-50%", "prev_day_null"] > 0.05
    assert table.loc["50-65%", "prev_day_null"] < 0.05
    assert (table.loc[["65-75%", "75-90%", "90-100%"], "prev_day_null"] < 0.03).all()


@pytest.mark.parametrize("target", ["today", "tomorrow"])
def test_cut_is_hour_neutral(built, fcfg, target):
    frame, _ = built
    threshold = fcfg.min_window_coverage_frac
    labelled = frame[frame[f"tmax_f_{target}"].notna()]
    by_hour = labelled.groupby("hour_lst")["obs_coverage_24h"].apply(
        lambda s: (s >= threshold).mean())
    skew = by_hour.loc[10:16].mean() - by_hour.loc[0:5].mean()
    assert abs(skew) < 0.03, f"{target}: retention skew {skew:+.1%} -- the cut is stripping by hour"


def test_coverage_is_the_24h_bin_count_over_48(built):
    """obs_coverage_24h is exactly its numerator over a full 24h of 30-min bins."""
    frame, _ = built
    assert np.allclose(frame["obs_bins_24h"] / 48.0, frame["obs_coverage_24h"])


def test_cut_is_exactly_the_threshold_filter(built, built_cut, fcfg):
    frame, _ = built
    manual = frame[frame["obs_coverage_24h"] >= fcfg.min_window_coverage_frac]
    assert len(manual) == len(built_cut)
    assert (built_cut["obs_coverage_24h"] >= fcfg.min_window_coverage_frac).all()


def test_delivered_table_passes_the_coverage_cut(delivered, fcfg):
    assert (delivered["obs_coverage_24h"] >= fcfg.min_window_coverage_frac).all()


def test_cut_is_target_independent(built, fcfg):
    """Coverage does not depend on which day is predicted, so both targets lose
    the same rows (docs/feature_engineering.md)."""
    frame, _ = built
    keep = frame["obs_coverage_24h"] >= fcfg.min_window_coverage_frac
    today_days = frame.loc[frame["tmax_f_today"].notna()]
    tomorrow_days = frame.loc[frame["tmax_f_tomorrow"].notna()]
    lost_today = today_days.loc[~keep.loc[today_days.index], "target_today"].nunique()
    lost_tomorrow = tomorrow_days.loc[~keep.loc[tomorrow_days.index], "target_tomorrow"].nunique()
    assert abs(lost_today - lost_tomorrow) <= 1
