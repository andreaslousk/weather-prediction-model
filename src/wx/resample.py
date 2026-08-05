"""Aggregate the QC'd 1-minute grid to the 30-minute training series.

Aggregation is deliberate, not incidental:

  tmpf_mean  -- the representative temperature for the half hour.
  tmpf_max   -- the highest single minute in the half hour. This is the one
                that matters: the downstream feature is a running daily max,
                and a mean would systematically under-report the true peak.

Bins are left-labelled and left-closed, so the row stamped 14:00Z covers
[14:00, 14:30) and contains no information from after its own label. That
keeps the series causal for a forecasting model.
"""

from __future__ import annotations

import pandas as pd

from .config import Config

BIN_LABEL = "left"
BIN_CLOSED = "left"


def to_30min(frame: pd.DataFrame, cfg: Config) -> pd.DataFrame:
    """Return a tidy frame keyed by timestamp_utc with 30-minute values."""
    if frame.empty:
        return pd.DataFrame(
            columns=["timestamp_utc", "tmpf_mean", "tmpf_max", "n_obs"]
        ).set_index("timestamp_utc")

    grouper = frame.resample(cfg.resample.bin, label=BIN_LABEL, closed=BIN_CLOSED)

    spec = {"tmpf": ["mean", "max", "count"]}
    for column in cfg.variables:
        if column != "tmpf":
            spec[column] = ["mean"]

    out = grouper.agg(spec)
    out.columns = [
        "n_obs" if stat == "count" else f"{column}_{stat}" for column, stat in out.columns
    ]

    # A bin built from a handful of minutes is not a trustworthy mean or max.
    # Null the values but keep n_obs, so the thinness stays visible downstream.
    thin = out["n_obs"] < cfg.resample.min_obs_per_bin
    value_columns = [c for c in out.columns if c != "n_obs"]
    out.loc[thin, value_columns] = pd.NA

    out.index.name = "timestamp_utc"
    return out.round(3)


def write(frame: pd.DataFrame, cfg: Config):
    cfg.processed_dir.mkdir(parents=True, exist_ok=True)
    path = cfg.processed_path
    frame.reset_index().to_parquet(path, index=False)
    return path
