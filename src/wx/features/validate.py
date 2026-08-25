"""Printed report and the causality assertions, run on every build.

The assertions matter more than the report. A feature that peeks forward
invalidates every backtest built on it and does not otherwise announce itself
-- the table still looks plausible, the model just scores impossibly well. So
causality is re-checked mechanically on the finished frame rather than trusted
from how it was constructed.
"""

from __future__ import annotations

import pandas as pd

from ..config import Config
from .availability import assert_causal
from .config import FeaturesConfig
from .forecast import assert_lead_band


def report_build(name: str, counts: dict) -> None:
    print(f"\n{name}: {counts['rows_built']:,} rows built -> {counts['rows_kept']:,} kept")
    print("  dropped for want of an intersecting source (CLAUDE.md rule 8):")
    print(f"    no forecast issued before cutoff : {counts['no_forecast']:,}")
    print(f"    no CLI label for the target day  : {counts['no_label']:,}")
    print(f"    no observation visible yet       : {counts['no_observation']:,}")
    collapsed = counts.get("collapsed_duplicate_instants", 0)
    if collapsed:
        print(f"  collapsed {collapsed:,} duplicate rows where a forecast issuance and an "
              "observation\n    bin close landed on the same instant with an identical "
              "feature vector\n    (trigger records both, e.g. `forecast+observation`)")


def assert_no_leakage(rows: pd.DataFrame, cfg: Config, fcfg: FeaturesConfig) -> None:
    """Every source timestamp must sit strictly before the row's own cutoff."""
    assert_causal(rows, "cutoff", {
        "fcst_issue_time": "lt",     # the run must already have happened
        "obs_visible_through": "lt",  # the newest readable bin LABEL
        "obs_bin": "lt",              # the bin the last values came from
        "fcst_rest_issue_time": "lt",  # the run behind the rest-of-day max
    })
    ahead = rows["fcst_rest_first_target"] <= rows["cutoff"]
    if ahead.any():
        raise AssertionError(
            f"CAUSALITY VIOLATION: {ahead.sum():,} rows summarise a forecast "
            "hour at or before their own cutoff in the rest-of-day max."
        )
    bin_width = pd.Timedelta(cfg.resample.bin)
    latest_close = rows["obs_bin"] + bin_width
    late = latest_close > rows["cutoff"]
    if late.any():
        raise AssertionError(
            f"CAUSALITY VIOLATION: {late.sum():,} rows read a bin that had not "
            f"closed at their cutoff. observation_lag_bins="
            f"{fcfg.observation_lag_bins} is too small for a "
            f"{cfg.resample.bin} bin."
        )
    forward = rows["fcst_target_time"] <= rows["fcst_issue_time"]
    if forward.any():
        raise AssertionError(
            f"CLAUDE.md rule 6: {forward.sum():,} rows carry a forecast whose "
            "target is at or before its issue time."
        )


def assert_label_is_cli(rows: pd.DataFrame, labels: pd.DataFrame) -> None:
    """The label must be stage 3's CLI value for the target day. Rule 1.

    Checked by re-deriving it from the labels table and comparing, so a future
    refactor that quietly sources the target from `tmpf_max`, a forecast `txn`
    or a running max fails here instead of training silently against a feature.
    """
    expected = rows["target_local_day"].map(labels.set_index("local_day")["tmax_f"])
    mismatched = (rows["tmax_f"] != expected) & expected.notna()
    if mismatched.any():
        raise AssertionError(
            f"CLAUDE.md rule 1 VIOLATION: {mismatched.sum():,} rows carry a "
            "tmax_f that is not the CLI label for their target day."
        )
    for suspect in ("day_tmpf_max_so_far", "obs_tmpf_max_24h", "fcst_txn_f"):
        if suspect in rows.columns and rows[suspect].equals(rows["tmax_f"]):
            raise AssertionError(
                f"CLAUDE.md rule 1 VIOLATION: the label column is identical to "
                f"{suspect!r}. The label comes from CLI and nothing else."
            )


def report_coverage(name: str, rows: pd.DataFrame, fcfg: FeaturesConfig) -> None:
    """Coverage as measured, and what a candidate cut would keep. NO cut applied."""
    print(f"\n{name}: observation coverage of the trailing 24h each row may see")
    frac = rows["obs_coverage_24h"]
    print(f"  rows {len(rows):,} · mean {frac.mean():.1%} · "
          f"median {frac.median():.1%} · zero-coverage rows {(frac == 0).sum():,}")
    print("  rows surviving a candidate threshold, by year "
          "(REPORT ONLY -- open decision (c) is unresolved, nothing is dropped):")
    year = rows["target_local_day"].dt.year
    header = "    threshold  " + "".join(f"{y:>10}" for y in sorted(year.unique())) + f"{'total':>12}"
    print(header)
    for candidate in (0.0, 0.50, 0.65, 0.75, 0.90):
        keep = frac >= candidate
        cells = "".join(f"{int(keep[year == y].sum()):>10,}" for y in sorted(year.unique()))
        print(f"    >= {candidate:4.0%}   {cells}{int(keep.sum()):>12,}")
    if fcfg.coverage_cut_is_resolved:
        print(f"  CONFIGURED CUT: >= {fcfg.min_window_coverage_frac:.0%} (decision (c) resolved)")
    else:
        print("  features.min_window_coverage_frac is null -- decision (c) is UNRESOLVED "
              "(docs/STATE.md); no cut applied, every row emitted with coverage measured.")


def report_forecast(name: str, rows: pd.DataFrame, fcfg: FeaturesConfig) -> None:
    low, high = assert_lead_band(rows, fcfg)
    age = rows["fcst_age_h"]
    print(f"\n{name}: forecast side ({fcfg.forecast_model} only, CLAUDE.md rule 8)")
    print(f"  lead to target      {low:.0f}h .. {high:.0f}h "
          f"(product band {fcfg.forecast_model} covers it -- no structural nulls)")
    print(f"  txn age at cutoff   median {age.median():.1f}h · p99 {age.quantile(.99):.1f}h "
          f"· max {age.max():.1f}h  (txn for day D stops refreshing at the 07Z run)")
    rest_age = rows["fcst_rest_age_h"]
    have = rows["fcst_tmp_rest_max_f"].notna()
    print(f"  rest-of-day tmp max present on {have.sum():,}/{len(rows):,} rows "
          f"({have.mean():.1%}); run age median {rest_age.median():.1f}h "
          f"· max {rest_age.max():.1f}h")


def run_all(name: str, rows: pd.DataFrame, labels: pd.DataFrame,
            cfg: Config, fcfg: FeaturesConfig) -> None:
    assert_no_leakage(rows, cfg, fcfg)
    assert_label_is_cli(rows, labels)
    print(f"\n{name}: causality assertions PASSED "
          "(no row reads a bin that had not closed, or a run not yet issued)")
    report_forecast(name, rows, fcfg)
    report_coverage(name, rows, fcfg)


def report_cut(name: str, before: int, after: int, fcfg: FeaturesConfig) -> None:
    """What decision (c)'s confirmed cut actually removed, on every build."""
    print(f"\n{name}: decision (c) cut applied at "
          f">= {fcfg.min_window_coverage_frac:.0%} of the trailing-24h window")
    print(f"  {before:,} rows -> {after:,} kept "
          f"({after / before:.1%}); {before - after:,} removed as under-covered")
