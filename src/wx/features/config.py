"""Typed view over config.yaml's `features:` section.

Separate from `wx.config` for the same reason the forecast and label stages
have their own: a stage's tunables load with that stage, and `wx.config` stays
the thing every stage shares.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

import yaml

from ..config import DEFAULT_CONFIG


@dataclass(frozen=True)
class FeatureConfig:
    day_of_cutoff_local_hour: int
    peak_window_local_hours: tuple[int, int]
    min_coverage_frac: float
    observed_lag_days: Sequence[int]

    @property
    def peak_start(self) -> int:
        return self.peak_window_local_hours[0]

    @property
    def peak_end(self) -> int:
        return self.peak_window_local_hours[1]


def load_feature_config(path: Path | str = DEFAULT_CONFIG) -> FeatureConfig:
    with open(path) as handle:
        raw = yaml.safe_load(handle)["features"]

    cfg = FeatureConfig(
        day_of_cutoff_local_hour=int(raw["day_of_cutoff_local_hour"]),
        peak_window_local_hours=tuple(raw["peak_window_local_hours"]),
        min_coverage_frac=float(raw["min_coverage_frac"]),
        observed_lag_days=tuple(int(d) for d in raw["observed_lag_days"]),
    )
    _check(cfg)
    return cfg


def _check(cfg: FeatureConfig) -> None:
    if not 0 <= cfg.day_of_cutoff_local_hour < 24:
        raise ValueError(
            f"features.day_of_cutoff_local_hour must be a local standard hour "
            f"in [0, 24); got {cfg.day_of_cutoff_local_hour}"
        )
    if len(cfg.peak_window_local_hours) != 2 or cfg.peak_start >= cfg.peak_end:
        raise ValueError(
            f"features.peak_window_local_hours must be [start, end) with "
            f"start < end; got {list(cfg.peak_window_local_hours)}"
        )
    if not 0.0 <= cfg.min_coverage_frac <= 1.0:
        raise ValueError(
            f"features.min_coverage_frac is a share of populated bins and must "
            f"be in [0, 1]; got {cfg.min_coverage_frac}"
        )
    if any(d < 1 for d in cfg.observed_lag_days):
        raise ValueError(
            "features.observed_lag_days must all be >= 1 -- lag 0 would be day "
            "D itself, which is exactly the leak this stage exists to prevent"
        )
