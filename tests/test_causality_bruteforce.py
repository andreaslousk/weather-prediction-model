"""Brute-force causality check -- recompute from stage 1/2/3, not from stage 4.

docs/feature_engineering.md records that stage 4's per-target causality was
"brute-force re-verified against stage 1 ... recomputing features from the raw
series without using any of this stage's code", and that this method caught
three defects every summary table had missed. This test makes that standing.

"Stage 1 raw data" here means stage 1's delivered 30-minute series -- the
untouched INPUT to stage 4 -- recomputed with plain pandas. Re-deriving stage
1's own QC/resample is stage 1's concern, not this stage's.

Checked INDEPENDENTLY PER TARGET (docs/STATE.md): the two targets have
different lead structure and the `tomorrow` target must be strictly blind to
its own day.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from wx.dayboundary import local_standard_index

SAMPLE = 500
SEED = 20260909
WINDOW = pd.Timedelta("24h")


@pytest.fixture(scope="module")
def sample(built_cut):
    return built_cut.sample(n=min(SAMPLE, len(built_cut)), random_state=SEED)


@pytest.fixture(scope="module")
def obs_indexed(sources, cfg):
    observed, _, _ = sources
    lsd = local_standard_index(observed.index, cfg.station).normalize()
    return observed.assign(_lsd=lsd)


@pytest.fixture(scope="module")
def nbs_cycles(sources, fcfg):
    _, forecasts, _ = sources
    cycles = np.sort(
        forecasts.loc[forecasts["model"] == fcfg.forecast_model, "issue_time"].unique()
    )
    return pd.DatetimeIndex(cycles)


def _visible_bound(cutoff, cfg, fcfg):
    return cutoff - fcfg.observation_lag_bins * pd.Timedelta(cfg.resample.bin)


# --------------------------------------------------------------------------- #
# direction: nothing a row carries may be timestamped at/after its own cutoff  #
# --------------------------------------------------------------------------- #

def test_no_observation_at_or_after_cutoff(sample, cfg, fcfg):
    bin_width = pd.Timedelta(cfg.resample.bin)
    assert (sample["obs_visible_through"] < sample["cutoff"]).all()
    assert (sample["obs_bin"] < sample["cutoff"]).all()
    # the matched bin must also have CLOSED before the cutoff
    assert ((sample["obs_bin"] + bin_width) <= sample["cutoff"]).all()
    # and it must respect the configured lag exactly
    expected = _visible_bound(sample["cutoff"], cfg, fcfg)
    assert (sample["obs_visible_through"] == expected).all()


def test_no_forecast_issued_at_or_after_cutoff(sample):
    for name in ("today", "tomorrow"):
        issue = sample[f"fcst_{name}_issue_time"]
        assert (issue < sample["cutoff"]).all()
        rest_issue = sample[f"fcst_{name}_rest_issue_time"].dropna()
        assert (rest_issue < sample.loc[rest_issue.index, "cutoff"]).all()
        # rule 6: a forecast's target is in the future of its issue
        assert (sample[f"fcst_{name}_lead_h"] > 0).all()


def test_forecast_respects_the_previous_completed_cycle_rule(sample, nbs_cycles):
    """A run counts only once a LATER cycle has already fired before the cutoff."""
    for name in ("today", "tomorrow"):
        for _, row in sample.iterrows():
            issue = row[f"fcst_{name}_issue_time"]
            cutoff = row["cutoff"]
            later = nbs_cycles[(nbs_cycles > issue) & (nbs_cycles < cutoff)]
            assert len(later) >= 1, (
                f"{name}: forecast {issue} carried at cutoff {cutoff} with no "
                "intervening cycle -- its bulletin may not have transmitted yet"
            )


def test_tomorrow_target_is_blind_to_its_own_day(sample, cfg):
    from wx.features.triggers import to_utc

    day_start = to_utc(pd.DatetimeIndex(sample["target_tomorrow"]), cfg)
    assert (sample["obs_visible_through"] < day_start).all()


# --------------------------------------------------------------------------- #
# values: recompute the observation features straight from stage 1            #
# --------------------------------------------------------------------------- #

def _recompute_row(row, observed, cfg, fcfg):
    vt = _visible_bound(row["cutoff"], cfg, fcfg)
    local_day = pd.Timestamp(row["local_day"])
    idx = observed.index
    tmax = observed["tmpf_max"]

    in_window = (idx > vt - WINDOW) & (idx <= vt)
    bins_24h = int(tmax[in_window].notna().sum())
    max_24h = tmax[in_window].max()

    vt_local_day = local_standard_index(pd.DatetimeIndex([vt]), cfg.station).normalize()[0]
    if vt_local_day != local_day:
        day_max_so_far = np.nan
    else:
        today_seen = (observed["_lsd"] == local_day) & (idx <= vt)
        day_max_so_far = tmax[today_seen].max()

    prev = tmax[observed["_lsd"] == (local_day - pd.Timedelta(days=1))].max()
    return {
        "obs_bins_24h": bins_24h,
        "obs_tmpf_max_24h": max_24h,
        "day_tmpf_max_so_far": day_max_so_far,
        "prev_day_tmpf_max": prev,
    }


def _close(a, b):
    if pd.isna(a) and pd.isna(b):
        return True
    if pd.isna(a) or pd.isna(b):
        return False
    return abs(float(a) - float(b)) < 1e-6


def test_observation_features_match_independent_recompute(sample, obs_indexed, cfg, fcfg):
    mismatches = []
    for _, row in sample.iterrows():
        expected = _recompute_row(row, obs_indexed, cfg, fcfg)
        for key, want in expected.items():
            got = row[key]
            if key == "obs_bins_24h":
                ok = int(got) == int(want)
            else:
                ok = _close(got, want)
            if not ok:
                mismatches.append(
                    f"{row['cutoff']} {key}: pipeline={got!r} recompute={want!r}"
                )
    assert not mismatches, "\n".join(mismatches[:20])


def test_labels_are_the_cli_value_for_each_target_day(sample, sources):
    _, _, labels = sources
    lookup = labels.set_index("local_day")["tmax_f"]
    for name, column in (("today", "target_today"), ("tomorrow", "target_tomorrow")):
        expected = sample[column].map(lookup)
        got = sample[f"tmax_f_{name}"]
        both = expected.notna() & got.notna()
        assert (got[both].astype(float) == expected[both].astype(float)).all()
        # and never silently sourced from a feature series
        assert not got.equals(sample["day_tmpf_max_so_far"])
        assert not got.equals(sample[f"fcst_{name}_txn_f"])
