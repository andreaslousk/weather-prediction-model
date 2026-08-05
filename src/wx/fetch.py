"""Backfill orchestration: walk the months, fill only what is missing."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import List

from .cache import RawCache
from .chunks import MonthChunk, month_chunks
from .config import Config
from .iem_client import IEMClient, IEMFatalError
from .parse import parse_1min_csv

log = logging.getLogger(__name__)


@dataclass
class FetchReport:
    fetched: List[str]
    skipped: List[str]
    refreshed: List[str]
    failed: List[str]

    def summary(self) -> str:
        return (
            f"fetched={len(self.fetched)} refreshed={len(self.refreshed)} "
            f"cached={len(self.skipped)} failed={len(self.failed)}"
        )


def planned_chunks(cfg: Config) -> List[MonthChunk]:
    return list(month_chunks(cfg.date_range.start, cfg.date_range.end))


def backfill(cfg: Config, force: bool = False) -> FetchReport:
    """Fetch every month in the configured range that is not already cached.

    Idempotent: a complete month already on disk is left alone. A month whose
    end is inside the archive's lag window is re-fetched, because the service
    may still be appending rows to it.
    """
    cache = RawCache(cfg)
    client = IEMClient(cfg)
    report = FetchReport([], [], [], [])

    for chunk in planned_chunks(cfg):
        final = chunk.is_final(cfg.date_range.lag_days)
        if cache.has(chunk) and final and not force:
            report.skipped.append(chunk.label)
            continue

        bucket = report.refreshed if cache.has(chunk) else report.fetched
        try:
            frame = parse_1min_csv(client.fetch_chunk(chunk), cfg.variables)
        except IEMFatalError as exc:
            # A bad station or malformed param will fail identically for every
            # remaining month -- stop rather than hammer the service 35 times.
            log.error("%s: %s", chunk.label, exc)
            report.failed.append(chunk.label)
            raise
        except Exception as exc:  # transient failure already retried internally
            log.error("%s: %s", chunk.label, exc)
            report.failed.append(chunk.label)
            continue

        if not final:
            log.info("%s is inside the %dd lag window; will refresh on next run",
                     chunk.label, cfg.date_range.lag_days)
        cache.write(chunk, frame)
        bucket.append(chunk.label)

    log.info("backfill complete: %s", report.summary())
    return report
