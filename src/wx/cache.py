"""On-disk cache of raw monthly pulls.

Layout:  data/raw/<network_id>/1min/<YYYY-MM>.parquet

One file per month, holding exactly what the endpoint returned (parsed to
types, nothing dropped). This is what makes re-runs free: a month already on
disk is never requested again unless it may still be growing.
"""

from __future__ import annotations

import logging
from typing import Sequence

import pandas as pd

from .chunks import MonthChunk
from .config import Config
from .parse import empty_frame

log = logging.getLogger(__name__)


class RawCache:
    def __init__(self, cfg: Config) -> None:
        self.cfg = cfg
        self.directory = cfg.raw_station_dir

    def path_for(self, chunk: MonthChunk):
        return self.directory / f"{chunk.label}.parquet"

    def has(self, chunk: MonthChunk) -> bool:
        return self.path_for(chunk).exists()

    def write(self, chunk: MonthChunk, frame: pd.DataFrame) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        path = self.path_for(chunk)
        frame.to_parquet(path, index=False)
        log.info("cached %s (%d rows) -> %s", chunk.label, len(frame), path)

    def read(self, chunk: MonthChunk) -> pd.DataFrame:
        return pd.read_parquet(self.path_for(chunk))

    def load_all(self, chunks: Sequence[MonthChunk]) -> pd.DataFrame:
        """Concatenate every cached chunk into one 1-minute frame."""
        frames = [self.read(chunk) for chunk in chunks if self.has(chunk)]
        if not frames:
            return empty_frame(self.cfg.variables)
        return pd.concat(frames, ignore_index=True)
