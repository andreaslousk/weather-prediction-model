"""Backfill orchestration for CLI years. Fills only what is missing.

Mirrors stages 1-2's contract: a year already on disk and fully ended is never
re-requested, a year still in progress is refreshed, and an interrupted
backfill resumes on the next run.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date

from ..config import Fetch
from ..http import HttpFatalError
from .cache import LabelRawCache
from .cli_client import CLIClient
from .config import LabelConfig
from .year_chunks import year_chunks

log = logging.getLogger(__name__)


@dataclass
class LabelFetchReport:
    fetched: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    refreshed: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)

    def summary(self) -> str:
        return (
            f"fetched={len(self.fetched)} refreshed={len(self.refreshed)} "
            f"cached={len(self.skipped)} failed={len(self.failed)}"
        )


def backfill_labels(
    lcfg: LabelConfig,
    fetch: Fetch,
    start: date,
    end: date,
    force: bool = False,
) -> LabelFetchReport:
    cache = LabelRawCache(lcfg)
    client = CLIClient(lcfg, fetch)
    report = LabelFetchReport()

    for chunk in year_chunks(start, end):
        final = chunk.is_final()
        if cache.has(chunk) and final and not force:
            report.skipped.append(chunk.label)
            continue

        bucket = report.refreshed if cache.has(chunk) else report.fetched
        try:
            text = client.fetch_chunk(chunk)
        except HttpFatalError as exc:
            # A bad station fails identically for every remaining year --
            # stop rather than hammer the service.
            log.error("%s: %s", chunk.label, exc)
            report.failed.append(chunk.label)
            raise
        except Exception as exc:  # transient, already retried internally
            log.error("%s: %s", chunk.label, exc)
            report.failed.append(chunk.label)
            continue

        cache.write(chunk, text)
        bucket.append(chunk.label)

    log.info("label backfill complete: %s", report.summary())
    return report
