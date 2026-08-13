"""Backfill orchestration for NBM months. Fills only what is missing.

Mirrors stage 1's contract: a complete month on disk is never re-requested, a
month inside the archive's lag window is refreshed, and an interrupted backfill
resumes on the next run.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date
from typing import List

from ..chunks import MonthChunk, month_chunks
from ..config import Config
from ..http import HttpFatalError
from .cache import ForecastRawCache
from .config import ForecastConfig
from .nbm_client import NBMClient
from .nbm_parse import parse_mos_csv

log = logging.getLogger(__name__)


@dataclass
class ForecastFetchReport:
    fetched: List[str] = field(default_factory=list)
    skipped: List[str] = field(default_factory=list)
    refreshed: List[str] = field(default_factory=list)
    failed: List[str] = field(default_factory=list)
    empty: List[str] = field(default_factory=list)

    def summary(self) -> str:
        return (
            f"fetched={len(self.fetched)} refreshed={len(self.refreshed)} "
            f"cached={len(self.skipped)} empty={len(self.empty)} "
            f"failed={len(self.failed)}"
        )


def backfill_nbm(
    cfg: Config,
    fcfg: ForecastConfig,
    start: date,
    end: date,
    force: bool = False,
) -> ForecastFetchReport:
    cache = ForecastRawCache(fcfg)
    client = NBMClient(fcfg, cfg.fetch)
    report = ForecastFetchReport()
    chunks = list(month_chunks(start, end))

    for model in fcfg.nbm.models:
        for chunk in chunks:
            tag = f"{model} {chunk.label}"
            final = chunk.is_final(cfg.date_range.lag_days)
            if cache.has(chunk, model) and final and not force:
                report.skipped.append(tag)
                continue

            bucket = report.refreshed if cache.has(chunk, model) else report.fetched
            try:
                frame = parse_mos_csv(client.fetch_chunk(chunk, model))
            except HttpFatalError as exc:
                # A bad station or model fails identically for every remaining
                # month -- stop rather than hammer the service.
                log.error("%s: %s", tag, exc)
                report.failed.append(tag)
                raise
            except Exception as exc:  # transient, already retried internally
                log.error("%s: %s", tag, exc)
                report.failed.append(tag)
                continue

            if frame.empty:
                # A real answer: the archive has no runs for this month. Recorded
                # as such, never filled or substituted.
                report.empty.append(tag)
            cache.write(chunk, model, frame)
            bucket.append(tag)

    log.info("NBM backfill complete: %s", report.summary())
    return report


__all__ = ["ForecastFetchReport", "backfill_nbm", "MonthChunk"]
