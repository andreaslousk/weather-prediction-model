"""Typed view over the `label:` block of config.yaml.

Loaded separately from `wx.config.load_config`, same reason as
`wx.forecast.config`: stage 1 must keep working byte-for-byte whether or not
this block exists.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml

from ..config import DEFAULT_CONFIG, REPO_ROOT


@dataclass(frozen=True)
class CLI:
    """The IEM CLI JSON service's view of one station.

    `station_id` is stated explicitly per station and never derived, for the
    same reason `Station.network_id` and `NBM.station_id` are: the id a
    service files a station under is that service's convention, and guessing
    it wrong yields either an error or -- far worse -- valid data for a
    different station.
    """

    station_id: str
    base_url: str
    pil: str


@dataclass(frozen=True)
class LabelConfig:
    cli: CLI
    raw_dir: Path

    @property
    def raw_station_dir(self) -> Path:
        return self.raw_dir / self.cli.station_id / "cli"


def load_label_config(path: Path | str = DEFAULT_CONFIG) -> LabelConfig:
    with open(path) as handle:
        raw = yaml.safe_load(handle)

    if "label" not in raw:
        raise ValueError(f"{path} has no `label:` block")
    block = raw["label"]
    cli = CLI(
        station_id=block["cli"]["station_id"],
        base_url=block["cli"]["base_url"],
        pil=block["cli"]["pil"],
    )
    raw_dir = Path(block["raw_dir"])
    cfg = LabelConfig(
        cli=cli,
        raw_dir=raw_dir if raw_dir.is_absolute() else REPO_ROOT / raw_dir,
    )
    _check(cfg)
    return cfg


def _check(cfg: LabelConfig) -> None:
    if not cfg.cli.station_id:
        raise ValueError(
            "label.cli.station_id is required and must be looked up for this "
            "station -- it is deliberately not derived from station.id"
        )
    if not cfg.cli.pil:
        raise ValueError(
            "label.cli.pil is required and must be looked up for this station "
            "-- it is deliberately not derived from station.id"
        )
