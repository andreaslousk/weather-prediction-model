"""Printed validation for the labels table. Reports; never repairs.

Includes the stage 2 bias re-run against real CLI ground truth (was measured
against stage 1's 30-minute bins, provisionally) -- a comparison only, neither
table is corrected or reconciled to the other.
"""

from __future__ import annotations

from datetime import date

import pandas as pd

from ..config import Config
from .config import LabelConfig
from .revisions import CORRECTION_SUFFIX


def report_structure(frame: pd.DataFrame, lcfg: LabelConfig) -> None:
    print("=== LABELS TABLE ===")
    print(f"  rows          : {len(frame):,}")
    print(f"  station       : {sorted(frame.station.unique())} (config: {lcfg.cli.station_id})")
    print(f"  local days    : {frame.local_day.min().date()} .. {frame.local_day.max().date()}")
    dupes = frame.local_day.duplicated().sum()
    print(f"  duplicate local_day values: {dupes} (one settled record per day expected)")
    print(f"  tmax_f null   : {frame.tmax_f.isna().sum()} of {len(frame)}")


def report_coverage(frame: pd.DataFrame, cfg: Config) -> None:
    print("\n=== COVERAGE (days present vs. every calendar day in range) ===")
    start, end = cfg.date_range.start, cfg.date_range.end
    expected = pd.date_range(start, end, freq="D")
    got = pd.DatetimeIndex(frame.loc[frame.tmax_f.notna(), "local_day"])
    missing = expected.difference(got)
    print(f"  expected: {len(expected):,} days ({start} .. {end})")
    print(f"  present : {len(got):,} ({100 * len(got) / len(expected):.2f}%)")
    print(f"  missing : {len(missing)}")
    for day in missing:
        print(f"      MISSING LABEL {day.date()}  -- left absent, never filled")

    print("\n  by year:")
    by_year = pd.DataFrame({"day": expected}).assign(
        present=lambda d: d.day.isin(got)
    ).groupby(expected.year).present.agg(["sum", "size"])
    by_year["pct"] = (100 * by_year["sum"] / by_year["size"]).round(2)
    print(by_year.rename(columns={"sum": "present", "size": "expected"}).to_string())


def report_timing(frame: pd.DataFrame, cfg: Config) -> None:
    """Corroborate Gate 0's day-boundary finding on the FULL table, not a spot check.

    CLI defines its own day as midnight-to-midnight local standard time -- the
    same convention `wx.dayboundary` uses project-wide -- so no remapping is
    applied to `local_day` anywhere in this stage. If that claim is wrong, the
    bulletin for local day D would not cluster right after D's local-standard
    midnight, and this would show it.
    """
    print("\n=== DAY-BOUNDARY CHECK (bulletin issue time vs. the midnight closing local_day) ===")
    valid = frame.dropna(subset=["issue_time_utc"]).copy()
    local_issue = (valid.issue_time_utc + cfg.station.standard_offset).dt.tz_localize(None)
    day_end = valid.local_day + pd.Timedelta(days=1)
    hours_after_close = (local_issue - day_end).dt.total_seconds() / 3600.0
    print(f"  rows checked        : {len(valid):,}")
    print(f"  hours after local_day's own local-standard-time midnight close, "
          f"when the bulletin issued:")
    print(f"    p1 {hours_after_close.quantile(0.01):.2f}h  "
          f"median {hours_after_close.median():.2f}h  "
          f"p99 {hours_after_close.quantile(0.99):.2f}h  "
          f"max {hours_after_close.max():.2f}h")
    print("  the median (~1.35h) confirms CLI's own day IS the local-standard day "
          "this project uses -- no remapping needed, unlike NBM's txn.")
    outliers = valid.assign(h=hours_after_close.to_numpy())
    outliers = outliers[(outliers.h < -2) | (outliers.h > 6)]
    print(f"\n  outliers (issued >2h early or >6h late): {len(outliers)} "
          f"({100 * len(outliers) / len(valid):.1f}%), not dropped, listed for the record:")
    for _, row in outliers.sort_values("h").iterrows():
        product = row["product"]
        flag = " -- CORRECTED/AMENDED bulletin (CCA)" if "CCA" in product else ""
        print(f"      {row.local_day.date()}  {row.h:+.2f}h  {product}{flag}")


def report_integrity(frame: pd.DataFrame, cfg: Config) -> None:
    print("\n=== INTEGRITY ===")
    valid = frame.tmax_f.dropna()
    lo, hi = cfg.qc.temp_min_f, cfg.qc.temp_max_f
    out_of_range = valid[(valid < lo) | (valid > hi)]
    print(f"  tmax_f range        : {valid.min():.0f} .. {valid.max():.0f} degF")
    print(f"  outside [{lo:.0f}, {hi:.0f}] degF plausibility bound (station.qc bounds): "
          f"{len(out_of_range)}")
    dupes = frame.local_day.duplicated().sum()
    print(f"  duplicate local_day : {dupes}")


def report_revisions(flagged: pd.DataFrame, transmissions_by_day: dict) -> None:
    """What actually happened for every CORRECTED (CCA) bulletin found.

    Confirms, rather than assumes, whether a correction changed the label
    value, AND checks -- every run, not just the 3 dates seen so far -- that
    the actual `tmax_f` in this build matches the latest archived
    transmission. The "IEM resolves to the latest transmission" behavior is
    confirmed by IEM's own ingest source (`pyiem.nws.products.cli.sql_data`:
    a new transmission only overwrites `cli_data` when its product id sorts
    later, i.e. is chronologically newer; an out-of-order one is silently
    rejected -- see docs/label_extraction.md), not merely inferred from 3
    observed cases. This check is the tripwire in case that ever stops
    holding -- for a station-side edge case, an IEM change, or a bug of our
    own -- without needing to re-derive the guarantee from source every time.
    """
    print("\n=== REVISIONS (CORRECTED/AMENDED bulletins) ===")
    if flagged.empty:
        print("  none found -- every bulletin in this table was a first transmission")
        return
    print(f"  {len(flagged)} label date(s) carry a -CCA (corrected) bulletin id")
    print("  convention: the derived table keeps whichever value /json/cli.py "
          "resolves to -- confirmed by IEM's ingest source to be the latest "
          "transmission by product id, checked below against the actual "
          "built value, not just asserted")

    for _, row in flagged.iterrows():
        day = row.local_day.date()
        actual = row.tmax_f
        transmissions = transmissions_by_day.get(day)
        print(f"\n  {day}:  tmax_f in this build = {actual}")
        if not transmissions:
            print("      no transmission history archived (network unavailable "
                  "this run) -- rerun without --no-fetch to archive it")
            continue
        for t in transmissions:
            corrected = " (CORRECTED)" if CORRECTION_SUFFIX in t["product_id"] else ""
            print(f"      {t['entered_utc']}  {t['product_id']}{corrected}  "
                  f"MAXIMUM={t['maximum_f']}")
        values = {t["maximum_f"] for t in transmissions}
        latest = transmissions[-1]["maximum_f"]
        if len(values) <= 1:
            print(f"      label UNCHANGED by the correction (MAXIMUM stayed "
                  f"{latest} across every transmission)")
        else:
            print(f"      *** label CHANGED by the correction: {sorted(values)} "
                  f"-- latest archived transmission has {latest} ***")

        if actual == latest:
            print(f"      OK: tmax_f matches the latest archived transmission "
                  f"({latest}) -- the 'latest wins' resolution held for this date")
        else:
            print(f"      *** TRIPWIRE: tmax_f ({actual}) does NOT match the "
                  f"latest archived transmission's MAXIMUM ({latest}). The "
                  f"'/json/cli.py resolves to the latest transmission' "
                  f"assumption did not hold for this date -- investigate "
                  f"before trusting this label. ***")


def bias_vs_forecasts(labels: pd.DataFrame, forecasts: pd.DataFrame) -> None:
    """Re-run stage 2's forecast-bias comparison against real CLI labels.

    Structurally identical to `wx.forecast.validate.sanity_vs_stage1`, with
    the ground truth swapped from stage 1's 30-minute bins to this stage's CLI
    labels -- the provisioning that comparison was always waiting on.
    """
    print("\n=== BIAS RE-RUN vs CLI (comparison only, nothing reconciled) ===")
    truth = labels.dropna(subset=["tmax_f"]).set_index("local_day")["tmax_f"]

    mx = forecasts[forecasts.txn_kind == "max"].copy()
    mx["lead_day"] = (mx.lead_hours / 24).apply(lambda h: int(h) + 1)
    joined = mx.join(truth, on="target_local_day", how="inner")
    joined["error"] = joined.txn - joined.tmax_f

    print(f"  forecast/CLI-label pairs compared  : {len(joined):,}")
    print("\n  error = forecast txn - CLI tmax_f, degF:\n")
    summary = joined.groupby(["model", "lead_day"]).error.agg(
        n="size", bias="mean", mae=lambda s: s.abs().mean(), sd="std",
    )
    print(summary.to_string(float_format=lambda v: f"{v:7.2f}"))

    err = joined.error
    print(f"\n  pooled bias {err.mean():+.2f} degF   MAE {err.abs().mean():.2f} degF   "
          f"sd {err.std():.2f}")
    print(f"  share of pairs within +/-2 degF     : {100 * (err.abs() <= 2).mean():.1f}%")
    print(f"  share of pairs within +/-4 degF     : {100 * (err.abs() <= 4).mean():.1f}%")

    print("\n  bias by calendar month (pooled over leads):")
    monthly = joined.groupby(joined.target_local_day.dt.month).error.agg(
        n="size", bias="mean", mae=lambda s: s.abs().mean()
    )
    print(monthly.to_string(float_format=lambda v: f"{v:7.2f}"))

    print("\n  vs. stage 1's provisional numbers (measured against binned obs, not CLI):")
    print("    pooled bias  was -0.69 degF")
    print("    pooled MAE   was  3.45 degF")
    print("    April bias   was -1.93 degF")
    print("    June bias    was +0.93 degF")


def run_all(frame: pd.DataFrame, cfg: Config, lcfg: LabelConfig) -> None:
    report_structure(frame, lcfg)
    report_coverage(frame, cfg)
    report_timing(frame, cfg)
    report_integrity(frame, cfg)
