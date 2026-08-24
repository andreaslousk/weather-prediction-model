"""Splitting a date range into the yearly windows the CLI JSON endpoint takes.

IEM's `/json/cli.py` takes a single `year` integer per call and returns every
day of that calendar year for the station -- there is no `sts`/`ets` pair, so
this is a different chunk shape than the monthly datetime windows in
`wx.chunks`, which pair with endpoints that take explicit start/end times.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Iterator


@dataclass(frozen=True)
class YearChunk:
    label: str   # "2023"
    year: int

    def is_final(self, today: date | None = None) -> bool:
        """True once the calendar year has fully ended.

        The CLI bulletin for a day is finalized within ~1-2h of that day's
        local-standard-time midnight (verified in docs/label_extraction.md),
        nowhere near as laggy as the 1-minute ASOS archive. So a year that has
        fully ended needs no re-fetch; a year still in progress does, every
        run, since it can still gain days.
        """
        today = today or date.today()
        return today.year > self.year


def year_chunks(start: date, end: date) -> Iterator[YearChunk]:
    """Yield one chunk per calendar year touched by [start, end] inclusive."""
    for year in range(start.year, end.year + 1):
        yield YearChunk(label=str(year), year=year)
