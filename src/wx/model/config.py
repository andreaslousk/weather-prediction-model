"""Typed view over the `model:` block of config.yaml.

Loaded separately from `wx.config.load_config`, same reason as
`wx.features.config`: earlier stages must keep working byte-for-byte whether
or not this block exists.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path

import yaml

from ..config import DEFAULT_CONFIG

KNOWN_DISTRIBUTIONS = ("logit", "probit")


@dataclass(frozen=True)
class Split:
    train_end: date   # inclusive
    val_end: date      # inclusive; (train_end, val_end] is val, the rest is test


@dataclass(frozen=True)
class ModelConfig:
    split: Split
    ordinal_bin_width_f: float
    spline_df: int
    distr: str


def _as_date(value) -> date:
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value))


def load_model_config(path: Path | str = DEFAULT_CONFIG) -> ModelConfig:
    with open(path) as handle:
        raw = yaml.safe_load(handle)

    if "model" not in raw:
        raise ValueError(f"{path} has no `model:` block")
    block = raw["model"]
    cfg = ModelConfig(
        split=Split(
            train_end=_as_date(block["split"]["train_end"]),
            val_end=_as_date(block["split"]["val_end"]),
        ),
        ordinal_bin_width_f=float(block["ordinal_bin_width_f"]),
        spline_df=int(block["spline_df"]),
        distr=block["distr"],
    )
    _check(cfg)
    return cfg


def _check(cfg: ModelConfig) -> None:
    if cfg.split.train_end >= cfg.split.val_end:
        raise ValueError(
            f"model.split.train_end ({cfg.split.train_end}) must be before "
            f"val_end ({cfg.split.val_end})"
        )
    if cfg.ordinal_bin_width_f <= 0:
        raise ValueError("model.ordinal_bin_width_f must be positive")
    if cfg.ordinal_bin_width_f != 1.0:
        raise ValueError(
            "model.ordinal_bin_width_f != 1.0 -- only whole-degree categories "
            "are implemented (CLI's native resolution). A different width "
            "needs its own gate, confirmed against evidence, not a silent "
            "code change to support it."
        )
    if cfg.spline_df < 3:
        raise ValueError("model.spline_df must be >= 3 for a natural cubic spline")
    if cfg.distr not in KNOWN_DISTRIBUTIONS:
        raise ValueError(f"model.distr={cfg.distr!r}; known: {list(KNOWN_DISTRIBUTIONS)}")
