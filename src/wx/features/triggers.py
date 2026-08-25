"""When each model runs. One row per cutoff; the cutoff defines the row.

DAY-BEFORE -- event-driven, not a clock. A row exists at each instant during
    local-standard day D-1 at which new information actually arrived: a stage-1
    observation bin CLOSED (label + one bin), or an NBM run was ISSUED. Where
    the archive has a gap, no observation event fires and no row exists -- the
    cadence thins with the data instead of manufacturing rows over absent
    observations (CLAUDE.md rule 7).

    The window is left-closed, [00:00 LST on D-1, 00:00 LST on D), matching the
    project's left-closed convention. There is deliberately NO synthetic
    terminal row at midnight: the day-of table's hour-0 row is that handoff,
    and it sees exactly the same information.

DAY-OF -- a fixed hourly clock from local-standard midnight of D, because the
    thing being updated is an intraday running picture, not an arrival event.
    Hour 0 has no observation of D yet and is the handoff described above.
"""

from __future__ import annotations

import pandas as pd

from ..config import Config
from ..dayboundary import local_standard_index
from .config import FeaturesConfig
from .utc import canonical


def _to_utc(local_days: pd.DatetimeIndex, cfg: Config) -> pd.DatetimeIndex:
    """Local-standard wall time -> UTC instant. The offset is negative."""
    return canonical((local_days - pd.Timedelta(cfg.station.standard_offset)).tz_localize("UTC"))


def day_before_cutoffs(
    observed: pd.DataFrame, forecasts: pd.DataFrame, cfg: Config, fcfg: FeaturesConfig
) -> pd.DataFrame:
    """Event instants during D-1, labelled with the target day D they serve."""
    bin_width = pd.Timedelta(cfg.resample.bin)
    closes = observed.index[observed["tmpf_max"].notna()] + bin_width
    issues = pd.DatetimeIndex(forecasts["issue_time"].unique())

    events = pd.DataFrame(
        {"cutoff": canonical(closes.append(issues)),
         "trigger": ["observation"] * len(closes) + ["forecast"] * len(issues)}
    )
    # The event happens during local day L, so it informs target day L + 1.
    run_day = local_standard_index(pd.DatetimeIndex(events["cutoff"]), cfg.station).normalize()
    events["run_local_day"] = run_day
    events["target_local_day"] = run_day + pd.Timedelta(days=1)
    events = events.sort_values(["cutoff", "trigger"]).reset_index(drop=True)
    return events


def day_of_cutoffs(target_days: pd.DatetimeIndex, cfg: Config,
                   fcfg: FeaturesConfig) -> pd.DataFrame:
    """Hourly cutoffs within each target day, from local-standard midnight."""
    hours = list(fcfg.day_of_cutoff_hours)
    days = target_days.repeat(len(hours))
    offsets = pd.to_timedelta(hours * len(target_days), unit="h")
    local_cutoff = days + offsets
    return pd.DataFrame({
        "cutoff": _to_utc(pd.DatetimeIndex(local_cutoff), cfg),
        "trigger": "clock",
        "run_local_day": days,
        "target_local_day": days,
        "cutoff_hour_lst": hours * len(target_days),
    }).sort_values("cutoff").reset_index(drop=True)
