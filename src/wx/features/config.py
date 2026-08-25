"""Typed view over the `features:` block of config.yaml.

Loaded separately from `wx.config.load_config`, same reason as
`wx.forecast.config` and `wx.label.config`: earlier stages must keep working
byte-for-byte whether or not this block exists.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

import yaml

from ..config import DEFAULT_CONFIG

# Products this stage knows how to draw forecast features from. Anything else
# is a config error, not a silent pass-through: lead-time coverage differs per
# product, and that coverage is exactly what makes a column structurally
# absent rather than merely missing (CLAUDE.md rule 8).
KNOWN_FORECAST_MODELS = ("NBS", "NBE")

# Lead band each product actually serves, from docs/forecast_extraction.md.
# Used to assert at build time that the chosen product spans every
# (cutoff, target) pair the two models need.
MODEL_LEAD_BAND_HOURS = {"NBS": (5, 71), "NBE": (17, 359)}


@dataclass(frozen=True)
class FeaturesConfig:
    observation_lag_bins: int
    day_of_cutoff_hours: Sequence[int]
    trailing_window_hours: Sequence[int]
    forecast_model: str
    min_forecast_age_hours: float
    min_window_coverage_frac: float | None

    @property
    def coverage_cut_is_resolved(self) -> bool:
        """Open decision (c). False means: measure coverage, cut nothing."""
        return self.min_window_coverage_frac is not None

    def require_coverage_cut(self) -> float:
        """Refuse to invent a threshold for open decision (c).

        CLAUDE.md rules 11 and 12: (c) is unresolved, it is not a
        recommendation awaiting implementation, and stage 2's >=40/48
        comparison cut is an analysis convenience for one report that must not
        be promoted into this project's answer.
        """
        if self.min_window_coverage_frac is None:
            raise ValueError(
                "features.min_window_coverage_frac is null because open "
                "decision (c) -- the minimum per-day coverage threshold -- is "
                "UNRESOLVED (docs/STATE.md). This build will measure coverage "
                "on every row and cut nothing. Resolve (c) deliberately, "
                "against the model actually chosen, before setting it; do not "
                "copy stage 2's >=40/48 report cut into it."
            )
        return self.min_window_coverage_frac


def load_features_config(path: Path | str = DEFAULT_CONFIG) -> FeaturesConfig:
    with open(path) as handle:
        raw = yaml.safe_load(handle)

    if "features" not in raw:
        raise ValueError(f"{path} has no `features:` block")
    block = raw["features"]
    cfg = FeaturesConfig(
        observation_lag_bins=int(block["observation_lag_bins"]),
        day_of_cutoff_hours=tuple(block["day_of_cutoff_hours"]),
        trailing_window_hours=tuple(block["trailing_window_hours"]),
        forecast_model=block["forecast_model"],
        min_forecast_age_hours=float(block["min_forecast_age_hours"]),
        min_window_coverage_frac=(
            None if block["min_window_coverage_frac"] is None
            else float(block["min_window_coverage_frac"])
        ),
    )
    _check(cfg)
    return cfg


def _check(cfg: FeaturesConfig) -> None:
    if cfg.observation_lag_bins < 1:
        raise ValueError(
            "features.observation_lag_bins must be at least 1. Stage 1 bins are "
            "left-labelled and left-closed, so the bin stamped 14:00 covers "
            "[14:00, 14:30) and is not knowable until 14:30. A lag of 0 lets "
            "every row read half an hour of its own future (CLAUDE.md rule 4) "
            "while still producing a table that looks entirely plausible."
        )
    if cfg.forecast_model not in KNOWN_FORECAST_MODELS:
        raise ValueError(
            f"features.forecast_model={cfg.forecast_model!r}; "
            f"known: {list(KNOWN_FORECAST_MODELS)}"
        )
    if not cfg.trailing_window_hours or min(cfg.trailing_window_hours) <= 0:
        raise ValueError("features.trailing_window_hours must all be positive")
    bad = [h for h in cfg.day_of_cutoff_hours if not 0 <= h <= 23]
    if bad:
        raise ValueError(f"features.day_of_cutoff_hours out of range: {bad}")
    if cfg.min_forecast_age_hours < 0:
        raise ValueError(
            "features.min_forecast_age_hours must be >= 0. A negative value "
            "would admit forecasts issued after the row's own cutoff."
        )
    if cfg.min_window_coverage_frac is not None:
        if not 0.0 <= cfg.min_window_coverage_frac <= 1.0:
            raise ValueError("features.min_window_coverage_frac must be in [0, 1]")
