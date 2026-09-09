"""Printed report and the causality assertions, run on every build.

The assertions matter more than the report. A feature that peeks forward
invalidates every backtest built on it and does not otherwise announce itself
-- the table still looks plausible, the model just scores impossibly well. So
causality is re-checked mechanically on the finished frame rather than trusted
from how it was constructed.

WITH TWO TARGETS IN ONE TABLE, causality is checked PER TARGET rather than
once. It does hold by construction -- every feature is "as of the cutoff", and
the cutoff precedes both target days' remaining hours -- but "it should carry
over" is exactly the kind of reasoning this project does not accept in place of
a check, so each target gets its own assertion against its own day.
"""

from __future__ import annotations

import pandas as pd

from ..config import Config
from .assemble import TARGETS
from .availability import assert_causal
from .config import FeaturesConfig
from .forecast import assert_lead_band
from .triggers import HOURS_PER_DAY, to_utc


def report_build(counts: dict) -> None:
    print(f"\nrows: {counts['rows_built']:,} hourly cutoffs -> {counts['rows_kept']:,} kept")
    print("  dropped for want of an intersecting source (CLAUDE.md rule 8):")
    print(f"    no observation visible yet        : {counts['no_observation']:,}")
    for name in TARGETS:
        print(f"    no forecast for the {name:<8} day : {counts[f'no_forecast_{name}']:,}")
    print(f"  dropped for having no CLI label on EITHER target day (trains nothing): "
          f"{counts['no_label_either_target']:,}")
    print("  labelled rows per target (a row missing ONE label is kept -- it is still")
    print("  a valid example for the other target):")
    for name in TARGETS:
        print(f"    tmax_f_{name:<9}: {counts[f'labelled_{name}']:,}")


def assert_no_leakage(rows: pd.DataFrame, cfg: Config, fcfg: FeaturesConfig) -> None:
    """No row may carry a source timestamp at or after its own cutoff."""
    checks = {"obs_visible_through": "lt", "obs_bin": "lt"}
    for name in TARGETS:
        checks[f"fcst_{name}_issue_time"] = "lt"
        checks[f"fcst_{name}_rest_issue_time"] = "lt"
    assert_causal(rows, "cutoff", checks)

    bin_width = pd.Timedelta(cfg.resample.bin)
    late = (rows["obs_bin"] + bin_width) > rows["cutoff"]
    if late.any():
        raise AssertionError(
            f"CAUSALITY VIOLATION: {late.sum():,} rows read a bin that had not closed "
            f"at their cutoff. observation_lag_bins={fcfg.observation_lag_bins} is too "
            f"small for a {cfg.resample.bin} bin."
        )


def assert_causal_per_target(rows: pd.DataFrame, cfg: Config) -> dict:
    """Per target: nothing the row sees may come from after the cutoff.

    Checked independently for each target day rather than inferred from the
    other. Three distinct things are verified for each:

      1. The cutoff precedes the end of the target day -- the row is genuinely
         predicting something not yet fully determined.
      2. Every forecast the row carries for that target was ISSUED before the
         cutoff, and its own target time is in the future of its issue.
      3. No observation the row carries comes from the target day after the
         cutoff. For the `tomorrow` target that is strict: the row may hold no
         observation of the target day AT ALL.
    """
    findings = {}
    for name, column in TARGETS.items():
        day_end = to_utc(pd.DatetimeIndex(rows[column] + pd.Timedelta(days=1)), cfg)
        day_start = to_utc(pd.DatetimeIndex(rows[column]), cfg)

        after_end = rows["cutoff"] >= day_end
        if after_end.any():
            raise AssertionError(
                f"target `{name}`: {after_end.sum():,} rows cut off at or after the end of "
                "the day they predict -- the outcome is already fully determined."
            )
        issued = rows[f"fcst_{name}_issue_time"]
        bad = issued.notna() & (issued >= rows["cutoff"])
        if bad.any():
            raise AssertionError(
                f"target `{name}`: {bad.sum():,} rows carry a forecast issued at or after "
                "their own cutoff."
            )
        forward = rows[f"fcst_{name}_target_time"] <= issued
        if forward.any():
            raise AssertionError(
                f"CLAUDE.md rule 6, target `{name}`: {forward.sum():,} rows carry a forecast "
                "whose target is at or before its issue time."
            )
        # Observations of the target day. The row's newest readable bin LABEL
        # must be before the cutoff (checked above); here we additionally
        # confirm how much of the target day it can possibly have seen.
        sees_target_day = rows["obs_visible_through"] >= day_start
        overlap = int(sees_target_day.sum())
        if name == "tomorrow" and overlap:
            raise AssertionError(
                f"target `tomorrow`: {overlap:,} rows can read an observation from the day "
                "they are predicting. The cutoff must precede that day entirely."
            )
        findings[name] = {
            "rows": len(rows),
            "sees_any_of_target_day": overlap,
            "min_hours_before_day_end": float(
                ((day_end - rows["cutoff"]) / pd.Timedelta("1h")).min()),
            "max_hours_before_day_end": float(
                ((day_end - rows["cutoff"]) / pd.Timedelta("1h")).max()),
        }
    return findings


def assert_labels_are_cli(rows: pd.DataFrame, labels: pd.DataFrame) -> None:
    """Both label columns must be stage 3's CLI value for their own day. Rule 1."""
    lookup = labels.set_index("local_day")["tmax_f"]
    for name, column in TARGETS.items():
        expected = rows[column].map(lookup)
        mismatched = (rows[f"tmax_f_{name}"] != expected) & expected.notna()
        if mismatched.any():
            raise AssertionError(
                f"CLAUDE.md rule 1 VIOLATION: {mismatched.sum():,} rows carry a "
                f"tmax_f_{name} that is not the CLI label for their {name} day."
            )
        for suspect in ("day_tmpf_max_so_far", "obs_tmpf_max_24h", f"fcst_{name}_txn_f"):
            if suspect in rows.columns and rows[suspect].equals(rows[f"tmax_f_{name}"]):
                raise AssertionError(
                    f"CLAUDE.md rule 1 VIOLATION: tmax_f_{name} is identical to "
                    f"{suspect!r}. The label comes from CLI and nothing else."
                )


def assert_every_row_trains_something(rows: pd.DataFrame) -> None:
    """No row may carry a null for BOTH labels -- it would train neither target.

    `assemble.build` drops these, but the invariant is re-checked on the
    finished frame rather than trusted from the construction (same reason as
    the causality asserts): a row that trains nothing is not a training row,
    and one slipping through means every downstream consumer has to remember
    to filter it.
    """
    both_null = rows["tmax_f_today"].isna() & rows["tmax_f_tomorrow"].isna()
    if both_null.any():
        raise AssertionError(
            f"{both_null.sum():,} rows have neither tmax_f_today nor tmax_f_tomorrow. "
            "A row missing one label is fine; missing both trains nothing."
        )


def report_causality(findings: dict) -> None:
    print("\ncausality assertions PASSED, checked SEPARATELY FOR EACH TARGET")
    for name, f in findings.items():
        print(f"  target `{name}`: rows may see {f['sees_any_of_target_day']:,} observations "
              f"from inside the target day; cutoff sits "
              f"{f['min_hours_before_day_end']:.0f}-{f['max_hours_before_day_end']:.0f}h "
              "before that day ends")


def report_forecast(rows: pd.DataFrame, fcfg: FeaturesConfig) -> None:
    print(f"\nforecast side ({fcfg.forecast_model} only, previous-completed-cycle policy)")
    for name in TARGETS:
        low, high = assert_lead_band(rows, f"fcst_{name}", fcfg)
        age = rows[f"fcst_{name}_age_h"]
        have = rows[f"fcst_{name}_tmp_rest_max_f"].notna()
        print(f"  {name:<9} lead {low:.0f}-{high:.0f}h · run age median {age.median():.1f}h "
              f"· p99 {age.quantile(.99):.1f}h · rest-of-day max present "
              f"{have.mean():.1%}")


def report_coverage_per_target(rows: pd.DataFrame, fcfg: FeaturesConfig) -> None:
    """Decision (c) re-checked per target. MUST be called on the UNCUT frame.

    The cut is target-independent by construction -- coverage measures the
    trailing 24h of observations a row may see, which does not depend on which
    day is being predicted -- so both targets keep the same rows. What can
    still differ is the DAY-level consequence, because a day loses rows from
    its own hours under `today` but from the previous day's hours under
    `tomorrow`. Both are reported rather than one being inferred from the other.
    """
    threshold = fcfg.min_window_coverage_frac
    if threshold is None:
        print("\ndecision (c) unresolved -- no per-target cut to check")
        return
    print(f"\ndecision (c) re-checked PER TARGET, at >= {threshold:.0%} (pre-cut frame)")
    print(f"  {'target':<10}{'labelled':>10}{'kept':>10}{'kept %':>9}"
          f"{'hour skew':>11}{'target days':>13}{'days lost':>11}")
    for name, column in TARGETS.items():
        labelled = rows[rows[f"tmax_f_{name}"].notna()]
        keep = labelled["obs_coverage_24h"] >= threshold
        by_hour = labelled.groupby("hour_lst")["obs_coverage_24h"].apply(
            lambda s: (s >= threshold).mean())
        skew = by_hour.loc[10:16].mean() - by_hour.loc[0:5].mean()
        all_days = labelled[column].nunique()
        kept_days = labelled.loc[keep, column].nunique()
        print(f"  {name:<10}{len(labelled):>10,}{int(keep.sum()):>10,}{keep.mean():>9.1%}"
              f"{skew:>+11.1%}{kept_days:>13,}{all_days - kept_days:>11,}")
    print("  hour skew = retention over 10am-4pm minus retention over midnight-5am,")
    print("  local standard. Near zero means the cut is not stripping the hours in")
    print("  which the daily maximum actually occurs.")


def report_null_rates_per_target(rows: pd.DataFrame, fcfg: FeaturesConfig) -> None:
    """The knee behind (c), re-measured on this row shape, for each target."""
    bands = [-0.001, 0.001, 0.25, 0.50, 0.65, 0.75, 0.90, 1.001]
    names = ["0%", "1-25%", "25-50%", "50-65%", "65-75%", "75-90%", "90-100%"]
    print("\nthe (c) knee, re-measured per target (% of rows whose feature is NULL)")
    for name in TARGETS:
        labelled = rows[rows[f"tmax_f_{name}"].notna()].copy()
        band = pd.cut(labelled["obs_coverage_24h"], bands, labels=names)
        table = labelled.groupby(band, observed=True).agg(
            rows=("cutoff", "size"),
            prev_day_null=("prev_day_tmpf_max", lambda s: s.isna().mean() * 100),
            max24_null=("obs_tmpf_max_24h", lambda s: s.isna().mean() * 100),
        )
        print(f"  target `{name}`")
        for label, row in table.iterrows():
            print(f"    {str(label):<9} rows {int(row.rows):>6,} · prev-day max null "
                  f"{row.prev_day_null:>5.1f}% · 24h max null {row.max24_null:>5.1f}%")


def run_all(rows: pd.DataFrame, labels: pd.DataFrame, cfg: Config,
            fcfg: FeaturesConfig) -> None:
    assert_no_leakage(rows, cfg, fcfg)
    findings = assert_causal_per_target(rows, cfg)
    assert_labels_are_cli(rows, labels)
    assert_every_row_trains_something(rows)
    report_causality(findings)
    report_forecast(rows, fcfg)


def report_cut(before: int, after: int, fcfg: FeaturesConfig) -> None:
    print(f"\ndecision (c) cut applied at >= {fcfg.min_window_coverage_frac:.0%} "
          "of the trailing-24h window")
    print(f"  {before:,} rows -> {after:,} kept ({after / before:.1%}); "
          f"{before - after:,} removed as under-covered")
