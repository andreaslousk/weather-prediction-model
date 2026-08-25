"""When a row exists. One row per local-standard hour, full stop.

There is no event-driven regime and no per-target row shape. Every hour in the
configured range produces exactly one row, and that row carries whatever was
causally available at that hour. The same row then serves BOTH training
targets: it is a "day-of" example for its own local-standard day and a
"day-before" example for the next one.

Why a fixed clock rather than the event-driven cadence this stage first used:
an event-driven day-before regime fired a row on each new observation bin close
or NBM issuance, which produced ~36 rows a day against a fixed clock's 24 while
covering essentially the same days (966 vs 962 target days retained). It was
buying redundancy, not signal -- and it self-selected onto well-covered periods,
because a row could only exist where an observation had arrived. A fixed clock
samples outages too, which is why the measured per-row coverage is lower and
more honest.

The hour is the local STANDARD hour (CLAUDE.md rule 3) -- never the IANA zone.
"""

from __future__ import annotations

import pandas as pd

from ..config import Config
from .config import FeaturesConfig
from .utc import canonical, canonical_day

HOURS_PER_DAY = 24


def local_days(cfg: Config) -> pd.DatetimeIndex:
    """Every local-standard day in the configured range."""
    return pd.date_range(cfg.date_range.start, cfg.date_range.end, freq="D")


def to_utc(local_wall: pd.DatetimeIndex, cfg: Config) -> pd.DatetimeIndex:
    """Local-standard wall time -> UTC instant. The offset is negative (-5)."""
    return canonical((local_wall - pd.Timedelta(cfg.station.standard_offset)).tz_localize("UTC"))


def hourly_cutoffs(cfg: Config, fcfg: FeaturesConfig) -> pd.DataFrame:
    """One cutoff per local-standard hour, with the two target days it serves.

    `local_day` is the hour's OWN day -- the "today" target. `target_tomorrow`
    is the next one. Both are carried as columns so the forecast joins can key
    on them directly without either being privileged.
    """
    hours = list(fcfg.day_of_cutoff_hours)
    days = local_days(cfg)
    repeated = days.repeat(len(hours))
    offsets = pd.to_timedelta(hours * len(days), unit="h")

    frame = pd.DataFrame({
        "cutoff": to_utc(pd.DatetimeIndex(repeated + offsets), cfg),
        "local_day": repeated,
        "hour_lst": hours * len(days),
    })
    frame["local_day"] = canonical_day(frame["local_day"])
    frame["target_today"] = frame["local_day"]
    frame["target_tomorrow"] = canonical_day(frame["local_day"] + pd.Timedelta(days=1))
    # How far into the "today" target this row sits, and how long until the
    # "tomorrow" target begins. Both are functions of `hour_lst`, carried
    # explicitly so a model conditioning on either framing does not have to
    # re-derive it -- and so the two targets' very different lead structure is
    # visible in the table rather than implied by it.
    frame["hours_into_today"] = frame["hour_lst"]
    frame["hours_until_tomorrow"] = HOURS_PER_DAY - frame["hour_lst"]
    return frame.sort_values("cutoff").reset_index(drop=True)
