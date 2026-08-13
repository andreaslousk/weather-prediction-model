"""Typed view over config.yaml.

Loading is the only place that reads YAML; every other module takes a Config.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Sequence
from zoneinfo import ZoneInfo

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = REPO_ROOT / "config.yaml"


@dataclass(frozen=True)
class Station:
    """A station and the id the IEM 1-minute network files it under.

    `network_id` is stated explicitly per station, never derived. The
    KNYC -> NYC relationship looks like a "drop the leading K" rule, but it is
    not one we can rely on: the 1-minute network's ids are its own convention,
    and a blanket strip would quietly mangle any future station where it does
    not hold -- producing either a fetch error or, worse, a valid id for the
    wrong station. Adding a station means looking its id up and writing it down.
    """

    id: str
    network_id: str
    timezone: str
    standard_utc_offset_hours: int

    @property
    def standard_offset(self) -> timedelta:
        """The daily window's offset from UTC. Fixed year round, not the zone."""
        return timedelta(hours=self.standard_utc_offset_hours)


@dataclass(frozen=True)
class DateRange:
    start: date
    end: date
    lag_days: int


@dataclass(frozen=True)
class Fetch:
    base_url: str
    timeout_seconds: int
    max_retries: int
    backoff_base_seconds: float
    min_seconds_between_requests: float


@dataclass(frozen=True)
class QC:
    temp_min_f: float
    temp_max_f: float
    spike_window: int
    spike_threshold_f: float


@dataclass(frozen=True)
class Resample:
    bin: str
    min_obs_per_bin: int


@dataclass(frozen=True)
class Validate:
    gap_hours: float
    sample_week_start: date


@dataclass(frozen=True)
class Config:
    station: Station
    date_range: DateRange
    variables: Sequence[str]
    raw_dir: Path
    processed_dir: Path
    fetch: Fetch
    qc: QC
    resample: Resample
    validate: Validate

    @property
    def raw_station_dir(self) -> Path:
        return self.raw_dir / self.station.network_id / "1min"

    @property
    def processed_path(self) -> Path:
        return self.processed_dir / f"{self.station.network_id}_30min.parquet"


def _as_date(value) -> date:
    """YAML gives a date for `2023-01-01` but a str for `"2023-01-01"`."""
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value))


def _resolve(raw: str) -> Path:
    """Config paths are relative to the repo root unless absolute."""
    path = Path(raw)
    return path if path.is_absolute() else REPO_ROOT / path


def load_config(path: Path | str = DEFAULT_CONFIG) -> Config:
    with open(path) as handle:
        raw = yaml.safe_load(handle)

    dates = dict(raw["date_range"])
    dates["start"] = _as_date(dates["start"])
    dates["end"] = _as_date(dates["end"])
    checks = dict(raw["validate"])
    checks["sample_week_start"] = _as_date(checks["sample_week_start"])

    cfg = Config(
        station=Station(**raw["station"]),
        date_range=DateRange(**dates),
        variables=tuple(raw["variables"]),
        raw_dir=_resolve(raw["paths"]["raw_dir"]),
        processed_dir=_resolve(raw["paths"]["processed_dir"]),
        fetch=Fetch(**raw["fetch"]),
        qc=QC(**raw["qc"]),
        resample=Resample(**raw["resample"]),
        validate=Validate(**checks),
    )
    _check(cfg)
    return cfg


def _check(cfg: Config) -> None:
    if not cfg.station.network_id:
        raise ValueError(
            "station.network_id is required and must be looked up for this "
            "station -- it is deliberately not derived from station.id"
        )
    _check_standard_offset(cfg.station)
    if cfg.date_range.start > cfg.date_range.end:
        raise ValueError(
            f"date_range.start ({cfg.date_range.start}) is after end ({cfg.date_range.end})"
        )
    if "tmpf" not in cfg.variables:
        raise ValueError("variables must include 'tmpf' -- it is the target column")
    if cfg.qc.spike_window % 2 == 0:
        raise ValueError("qc.spike_window must be odd so the rolling median can be centered")


def _check_standard_offset(station: Station) -> None:
    """Fail loudly if the stated standard offset is not the zone's real one.

    The offset is what defines the daily window, so a wrong value would not
    error anywhere -- it would silently shift every day boundary by an hour.
    January is used because every northern-hemisphere zone is on standard time
    then; the check is a cross-check of two explicit facts, not a derivation.
    """
    zone = ZoneInfo(station.timezone)
    actual = datetime(2024, 1, 15, 12, tzinfo=zone).utcoffset()
    stated = station.standard_offset
    if actual != stated:
        raise ValueError(
            f"station.standard_utc_offset_hours is "
            f"{station.standard_utc_offset_hours}, but {station.timezone} is at "
            f"{actual} in January. The daily window is defined by this offset, "
            f"so a wrong value would shift every day boundary silently."
        )
