"""The project's day boundary. One implementation, used by every stage.

THE DAY IS THE LOCAL STANDARD-TIME DAY, YEAR ROUND.
---------------------------------------------------
NWS climate reports run midnight-to-midnight local *standard* time, which means
that during daylight saving the day runs 1 AM to 1 AM local. Using the IANA zone
(`America/New_York`) instead would shift the window by an hour for roughly eight
months a year -- which changed the observed daily max on 36 of 960 days at KNYC,
worst case 8.0 degF, wider than a 2 degF bucket.

Call `local_standard_day` rather than re-deriving the arithmetic. The offset is
negative (-5 for America/New_York), and a sign error shifts every boundary by
ten hours while still producing a table that looks entirely plausible.

Lives here, not in a stage package, because features, forecasts and labels must
all agree on where a day starts. Full finding:
docs/forecast_extraction.md#the-day-boundary--the-finding-that-matters-most
"""

from __future__ import annotations

import pandas as pd

from .config import Station


def local_standard_day(times: pd.Series, station: Station) -> pd.Series:
    """Map UTC instants to the local *standard*-time calendar day they fall in.

    Deliberately not `tz_convert(station.timezone)`: that would follow DST and
    move the boundary by an hour for most of the year.
    """
    shifted = times + pd.Timedelta(station.standard_offset)
    return shifted.dt.tz_localize(None).dt.normalize()


def local_standard_index(index: pd.DatetimeIndex, station: Station) -> pd.DatetimeIndex:
    """`local_standard_day` for a DatetimeIndex rather than a Series."""
    return (index + pd.Timedelta(station.standard_offset)).tz_localize(None)
