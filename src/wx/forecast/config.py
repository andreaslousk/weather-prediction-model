"""Typed view over the `forecast:` block of config.yaml.

Loaded separately from `wx.config.load_config` on purpose: stage 1 must keep
working byte-for-byte whether or not this block exists, so nothing here is
reachable from the stage-1 Config.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

import yaml

from ..config import DEFAULT_CONFIG, REPO_ROOT

# Models this stage knows how to key. Anything else is a config error rather
# than a silent pass-through, because lead-time structure differs per model.
KNOWN_NBM_MODELS = ("NBS", "NBE")


@dataclass(frozen=True)
class NBM:
    """The IEM MOS service's view of one station.

    `station_id` is stated explicitly per station and never derived, for the
    same reason `Station.network_id` is: the id that a service files a station
    under is that service's convention, and guessing it wrong yields either an
    error or -- far worse -- valid data for a different station.
    """

    station_id: str
    base_url: str
    models: Sequence[str]
    run_hours_utc: Sequence[int]


@dataclass(frozen=True)
class ForecastConfig:
    nbm: NBM
    raw_dir: Path

    def raw_model_dir(self, model: str) -> Path:
        return self.raw_dir / self.nbm.station_id / "nbm" / model


def load_forecast_config(path: Path | str = DEFAULT_CONFIG) -> ForecastConfig:
    with open(path) as handle:
        raw = yaml.safe_load(handle)

    if "forecast" not in raw:
        raise ValueError(f"{path} has no `forecast:` block")
    block = raw["forecast"]
    nbm = NBM(
        station_id=block["nbm"]["station_id"],
        base_url=block["nbm"]["base_url"],
        models=tuple(block["nbm"]["models"]),
        run_hours_utc=tuple(block["nbm"]["run_hours_utc"]),
    )
    raw_dir = Path(block["raw_dir"])
    cfg = ForecastConfig(
        nbm=nbm,
        raw_dir=raw_dir if raw_dir.is_absolute() else REPO_ROOT / raw_dir,
    )
    _check(cfg)
    return cfg


def _check(cfg: ForecastConfig) -> None:
    if not cfg.nbm.station_id:
        raise ValueError(
            "forecast.nbm.station_id is required and must be looked up for this "
            "station -- it is deliberately not derived from station.id"
        )
    unknown = set(cfg.nbm.models) - set(KNOWN_NBM_MODELS)
    if unknown:
        raise ValueError(
            f"forecast.nbm.models has unsupported entries {sorted(unknown)}; "
            f"known: {list(KNOWN_NBM_MODELS)}"
        )
