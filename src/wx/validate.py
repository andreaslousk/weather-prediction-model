"""Validation report -- printed facts, not assumptions.

Nothing here changes the data. It answers: how much did we get, where are the
holes, and does the series look like weather?
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from .config import Config

BINS_PER_DAY = 48


@dataclass
class Gap:
    start: pd.Timestamp
    end: pd.Timestamp

    @property
    def hours(self) -> float:
        return (self.end - self.start).total_seconds() / 3600


def coverage_by_month(frame: pd.DataFrame) -> pd.DataFrame:
    """Rows present vs. rows possible, per calendar month."""
    if frame.empty:
        return pd.DataFrame()

    present = frame["tmpf_mean"].notna()
    # to_period() warns on tz-aware input; the index is UTC by construction,
    # so dropping the offset here is lossless.
    months = frame.index.tz_localize(None).to_period("M")
    grouped = present.groupby(months)
    table = pd.DataFrame({"bins": grouped.size(), "with_temp": grouped.sum()})
    table["expected"] = [
        period.days_in_month * BINS_PER_DAY for period in table.index
    ]
    table["pct_missing"] = (
        100.0 * (1.0 - table["with_temp"] / table["expected"])
    ).round(2)
    table.index.name = "month"
    return table


def find_gaps(frame: pd.DataFrame, min_hours: float) -> list[Gap]:
    """Runs of consecutive bins with no temperature, longer than min_hours."""
    if frame.empty:
        return []

    missing = frame["tmpf_mean"].isna()
    if not missing.any():
        return []

    # Label each consecutive run of missing bins, then measure the long ones.
    runs = (missing != missing.shift()).cumsum()[missing]
    gaps = []
    for _, index in frame.index[missing].to_series().groupby(runs.values):
        start, end = index.iloc[0], index.iloc[-1] + pd.Timedelta("30min")
        gap = Gap(start, end)
        if gap.hours > min_hours:
            gaps.append(gap)
    return gaps


def report(frame: pd.DataFrame, cfg: Config) -> None:
    print("\n=== RESAMPLED SERIES ===")
    if frame.empty:
        print("  (empty -- nothing was fetched)")
        return

    temps = frame["tmpf_mean"]
    print(f"  rows (30-min bins)  : {len(frame):,}")
    print(f"  first bin (UTC)     : {frame.index.min()}")
    print(f"  last bin (UTC)      : {frame.index.max()}")
    print(f"  span                : {(frame.index.max() - frame.index.min()).days:,} days")
    print(f"  bins with temp      : {temps.notna().sum():,} ({temps.notna().mean():.2%})")
    print(f"  tmpf_mean range     : {temps.min():.1f} .. {temps.max():.1f} degF")
    print(f"  tmpf_max range      : {frame['tmpf_max'].min():.1f} .. {frame['tmpf_max'].max():.1f} degF")
    print(f"  median obs per bin  : {frame['n_obs'].median():.0f} of 30 minutes")

    print("\n=== COVERAGE BY MONTH (% of possible bins missing a temperature) ===")
    table = coverage_by_month(frame)
    with pd.option_context("display.max_rows", None):
        print(table.to_string())
    worst = table["pct_missing"].idxmax()
    print(f"\n  worst month: {worst} at {table.loc[worst, 'pct_missing']:.2f}% missing")

    print(f"\n=== GAPS LONGER THAN {cfg.validate.gap_hours}h ===")
    gaps = find_gaps(frame, cfg.validate.gap_hours)
    if not gaps:
        print("  none")
    else:
        for gap in gaps:
            print(f"  {gap.start} -> {gap.end}  ({gap.hours:.1f}h)")
        print(f"  {len(gaps)} gap(s), longest {max(g.hours for g in gaps):.1f}h")

    _sample_week(frame, cfg)


def _sample_week(frame: pd.DataFrame, cfg: Config) -> None:
    start = pd.Timestamp(cfg.validate.sample_week_start, tz="UTC")
    window = frame.loc[start : start + pd.Timedelta(days=7)]
    print(f"\n=== SAMPLE WEEK from {start.date()} ===")
    if window.empty:
        print("  (no data in this window -- check validate.sample_week_start)")
        return

    daily = window.groupby(window.index.date).agg(
        bins=("tmpf_mean", "size"),
        mean_f=("tmpf_mean", "mean"),
        daily_high_f=("tmpf_max", "max"),
        low_f=("tmpf_mean", "min"),
    ).round(1)
    print(daily.to_string())
    print("\n  first 6 bins:")
    print(window.head(6).to_string())
