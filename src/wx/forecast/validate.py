"""Printed validation for the forecasts table.

Reports; never repairs. The sanity check against stage 1 is a COMPARISON ONLY --
neither dataset is corrected or reconciled to the other. A large or structured
bias here is a finding, and is in fact the signal the eventual adjustment model
is meant to exploit.
"""

from __future__ import annotations

import pandas as pd

from ..config import Config
from ..dayboundary import local_standard_index
from ..validate import bins_per_day
from .config import ForecastConfig
from .keys import KEY_COLUMNS

# Analysis convenience ONLY -- how many 30-minute bins a day must have before
# its observed maximum is trustworthy enough to compare a forecast against.
# THIS IS NOT open decision (c). (c) is the project's per-day coverage
# threshold for a valid training day, it is UNRESOLVED, and it must be decided
# on its own terms against the model actually chosen. Do not promote this
# number to that role because it happened to be used here.
#
# Duplicated deliberately in scripts/inspect_views.py rather than shared: a
# single importable constant would look like the project's threshold, which is
# exactly what (c) has not decided. See docs/forecast_extraction.md.
COMPARISON_MIN_BINS = 40


def report_structure(frame: pd.DataFrame) -> None:
    print("=== FORECASTS TABLE ===")
    print(f"  rows          : {len(frame):,}")
    print(f"  models        : {sorted(frame.model.unique())}")
    print(f"  members       : {sorted(frame.member.unique())} "
          f"(NBM is deterministic; spread is tsd/xnd, not members)")
    print(f"  issue times   : {frame.issue_time.min()} .. {frame.issue_time.max()}")
    print(f"  target times  : {frame.target_time.min()} .. {frame.target_time.max()}")
    print(f"  local days    : {frame.target_local_day.min().date()} .. "
          f"{frame.target_local_day.max().date()}")

    dupes = frame.duplicated(subset=list(KEY_COLUMNS)).sum()
    print(f"  duplicate keys: {dupes}")

    print("\n  rows by model and lead band:")
    bands = pd.cut(frame.lead_hours, [0, 24, 48, 72, 120, 168, 240, 400],
                   labels=["<=24h", "24-48h", "48-72h", "72-120h", "120-168h",
                           "168-240h", ">240h"])
    print(pd.crosstab(bands, frame.model).to_string())


def report_runs(frame: pd.DataFrame, cfg: Config, fcfg: ForecastConfig) -> None:
    """Cycles present vs expected.

    Run hours come from config, never a literal here. THE SERVICE HAS CHANGED
    THEM: 01/07/13/19Z through 2026-04, then 00/06/12/18Z from 2026-05 (and NBE
    dropped to 00/12Z only). The configured 01/07/13/19 is correct for the
    2023-2025 range and wrong for anything past April 2026 -- extending the
    range means updating `forecast.nbm.run_hours_utc`, and this report is what
    will tell you, by showing every cycle as missing.
    """
    print("\n=== RUN COVERAGE ===")
    run_hours = tuple(fcfg.nbm.run_hours_utc)
    days = pd.date_range(cfg.date_range.start, cfg.date_range.end, freq="D", tz="UTC")
    expected = pd.DatetimeIndex(
        [d + pd.Timedelta(hours=h) for d in days for h in run_hours]
    )
    print(f"  expected cycles: {list(run_hours)} UTC, from config")
    for model, sub in frame.groupby("model"):
        got = pd.DatetimeIndex(sorted(sub.issue_time.unique()))
        missing = expected.difference(got)
        print(f"  {model}: {len(got):,} of {len(expected):,} cycles present, "
              f"{len(missing)} missing ({100 * len(missing) / len(expected):.2f}%)")
        for stamp in missing:
            print(f"      MISSING RUN {stamp}  -- left absent, never filled")


def report_daily_max(frame: pd.DataFrame) -> None:
    print("\n=== DAILY-MAX FORECASTS (txn at 00Z) BY LEAD ===")
    mx = frame[frame.txn_kind == "max"]
    print(f"  rows: {len(mx):,}   distinct local days: {mx.target_local_day.nunique():,}")
    by = mx.groupby(["model", mx.lead_hours.round().astype(int)]).size()
    counts = by.unstack(0, fill_value=0)
    print(counts.to_string())


def sanity_vs_stage1(frame: pd.DataFrame, cfg: Config) -> None:
    """Compare forecast daily max against stage 1's observed series."""
    print("\n=== SANITY CHECK vs STAGE 1 (comparison only, nothing reconciled) ===")
    obs = pd.read_parquet(cfg.processed_path)
    if "timestamp_utc" in obs.columns:
        obs = obs.set_index("timestamp_utc")
    obs = obs[["tmpf_max"]].dropna()

    local = local_standard_index(obs.index, cfg.station)
    daily = (
        pd.DataFrame({"day": pd.Index(local).normalize(), "t": obs.tmpf_max.to_numpy()})
        .groupby("day")
        .agg(observed_max=("t", "max"), n_bins=("t", "size"))
    )
    print(f"  observed days available            : {len(daily):,}")
    good = daily[daily.n_bins >= COMPARISON_MIN_BINS]
    print(f"  usable for comparison (>={COMPARISON_MIN_BINS} of {bins_per_day(cfg)} bins): {len(good):,}")
    print(f"    ^ analysis convenience only -- NOT open decision (c)")

    mx = frame[frame.txn_kind == "max"].copy()
    mx["lead_day"] = (mx.lead_hours / 24).apply(lambda h: int(h) + 1)
    joined = mx.join(good, on="target_local_day", how="inner")
    joined["error"] = joined.txn - joined.observed_max

    print(f"\n  forecast/observed pairs compared   : {len(joined):,}")
    print("\n  error = forecast txn - observed max, degF:\n")
    summary = joined.groupby(["model", "lead_day"]).error.agg(
        n="size", bias="mean", mae=lambda s: s.abs().mean(), sd="std",
        p10=lambda s: s.quantile(0.10), p90=lambda s: s.quantile(0.90),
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


def confirm_no_reanalysis(frame: pd.DataFrame) -> None:
    """Every row must be attributable to a run that precedes its valid time."""
    print("\n=== NO-REANALYSIS CHECK ===")
    bad = frame[frame.lead_hours <= 0]
    print(f"  rows with lead_hours <= 0 (would mean the run saw its own outcome): {len(bad)}")
    print(f"  minimum lead observed: {frame.lead_hours.min():.0f}h")
    print("  sources in this table: IEM NBM archive (NBS, NBE) -- as-issued model")
    print("  output only. No reanalysis product (ERA5 or otherwise) is fetched,")
    print("  cached, or joined anywhere in this pipeline.")


def run_all(frame: pd.DataFrame, cfg: Config, fcfg: ForecastConfig) -> None:
    report_structure(frame)
    report_runs(frame, cfg, fcfg)
    report_daily_max(frame)
    confirm_no_reanalysis(frame)
    sanity_vs_stage1(frame, cfg)
