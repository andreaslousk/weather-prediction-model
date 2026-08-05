"""Splitting a date range into the monthly windows we request and cache."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Iterator


@dataclass(frozen=True)
class MonthChunk:
    """One request window. `end` is exclusive, so windows tile without overlap."""

    label: str          # "2024-06"
    start: datetime     # UTC, inclusive
    end: datetime       # UTC, exclusive

    def is_final(self, lag_days: int, now: datetime | None = None) -> bool:
        """True once the archive has certainly finished filling this month.

        The IEM 1-minute archive trails real time, so a month that ended
        recently can still gain rows. Those are re-fetched rather than trusted.
        """
        now = now or datetime.now(timezone.utc)
        return self.end <= now - timedelta(days=lag_days)


def _next_month(day: date) -> date:
    return date(day.year + (day.month == 12), day.month % 12 + 1, 1)


def month_chunks(start: date, end: date) -> Iterator[MonthChunk]:
    """Yield one chunk per calendar month touched by [start, end] inclusive.

    Chunks are snapped to month boundaries, so re-running with a wider range
    reuses every cached month instead of straddling them.
    """
    cursor = date(start.year, start.month, 1)
    last = date(end.year, end.month, 1)
    while cursor <= last:
        following = _next_month(cursor)
        yield MonthChunk(
            label=f"{cursor.year:04d}-{cursor.month:02d}",
            start=datetime(cursor.year, cursor.month, 1, tzinfo=timezone.utc),
            end=datetime(following.year, following.month, 1, tzinfo=timezone.utc),
        )
        cursor = following
