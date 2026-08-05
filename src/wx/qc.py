"""Quality control on the raw 1-minute stream, before any resampling.

Everything here is conservative: a suspect reading becomes NaN rather than
being interpolated. Inventing values would leak into the daily-max feature the
model is eventually trained on.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict

import pandas as pd

from .config import Config


@dataclass
class QCReport:
    raw_rows: int = 0
    duplicate_timestamps: int = 0
    out_of_order: int = 0
    missing_temp: int = 0
    out_of_range: int = 0
    spikes: int = 0
    grid_minutes: int = 0
    valid_temps: int = 0
    extras: Dict[str, int] = field(default_factory=dict)

    def lines(self) -> list[str]:
        return [
            f"raw rows read           : {self.raw_rows:,}",
            f"duplicate timestamps    : {self.duplicate_timestamps:,} (dropped)",
            f"out-of-order timestamps : {self.out_of_order:,} (re-sorted)",
            f"missing temperature     : {self.missing_temp:,}",
            f"outside plausible range : {self.out_of_range:,} (nulled)",
            f"spikes vs rolling median: {self.spikes:,} (nulled)",
            f"minutes on full grid    : {self.grid_minutes:,}",
            f"valid temperatures      : {self.valid_temps:,} "
            f"({self.valid_temps / max(self.grid_minutes, 1):.1%} of grid)",
        ]


def clean(frame: pd.DataFrame, cfg: Config) -> tuple[pd.DataFrame, QCReport]:
    """Return a gap-filled 1-minute grid of QC'd values, plus a report.

    The result is reindexed onto every minute in the covered span, so absent
    observations are explicit NaNs rather than silently missing rows. That
    makes coverage arithmetic downstream a simple count.
    """
    report = QCReport(raw_rows=len(frame))
    if frame.empty:
        return frame.set_index("timestamp_utc"), report

    frame = frame.copy()

    # Out-of-order arrivals: count them, then sort. Prefer rows that actually
    # carry a temperature when the same minute appears twice.
    report.out_of_order = int((frame["timestamp_utc"].diff() < pd.Timedelta(0)).sum())
    frame["_has_temp"] = frame["tmpf"].notna()
    frame = frame.sort_values(["timestamp_utc", "_has_temp"], ascending=[True, False])

    before = len(frame)
    frame = frame.drop_duplicates(subset="timestamp_utc", keep="first")
    report.duplicate_timestamps = before - len(frame)
    frame = frame.drop(columns="_has_temp").set_index("timestamp_utc")

    report.missing_temp = int(frame["tmpf"].isna().sum())

    # Reindex onto a complete minute grid covering the observed span.
    # Endpoints are already tz-aware UTC; passing tz= again would conflict.
    grid = pd.date_range(frame.index.min(), frame.index.max(), freq="1min")
    frame = frame.reindex(grid)
    frame.index.name = "timestamp_utc"
    report.grid_minutes = len(frame)

    temp = frame["tmpf"]

    # 1. Hard plausibility bounds -- catches stuck sensors and sentinel values.
    out_of_range = temp.notna() & (
        (temp < cfg.qc.temp_min_f) | (temp > cfg.qc.temp_max_f)
    )
    report.out_of_range = int(out_of_range.sum())
    temp = temp.mask(out_of_range)

    # 2. Spike/dropout filter. A centered rolling median is a robust local
    #    expectation: real air temperature moves smoothly minute to minute,
    #    so a large deviation from neighbours is instrument noise, not weather.
    median = temp.rolling(cfg.qc.spike_window, center=True, min_periods=3).median()
    spikes = temp.notna() & median.notna() & (
        (temp - median).abs() > cfg.qc.spike_threshold_f
    )
    report.spikes = int(spikes.sum())
    temp = temp.mask(spikes)

    frame["tmpf"] = temp
    report.valid_temps = int(temp.notna().sum())
    return frame, report
