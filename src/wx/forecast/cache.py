"""Immutable on-disk cache of raw NBM pulls.

Layout:  data/raw/forecast/<station_id>/nbm/<model>/<YYYY-MM>.parquet

One file per model per month, holding exactly what the endpoint returned. Files
here are never edited in place; every derivation is replayable from them
without touching the network.
"""

from __future__ import annotations

import logging
from typing import Sequence

import pandas as pd

from ..chunks import MonthChunk
from .config import ForecastConfig
from .nbm_parse import empty_frame

log = logging.getLogger(__name__)


class ForecastRawCache:
    def __init__(self, cfg: ForecastConfig) -> None:
        self.cfg = cfg

    def path_for(self, chunk: MonthChunk, model: str):
        return self.cfg.raw_model_dir(model) / f"{chunk.label}.parquet"

    def has(self, chunk: MonthChunk, model: str) -> bool:
        return self.path_for(chunk, model).exists()

    def write(self, chunk: MonthChunk, model: str, frame: pd.DataFrame) -> None:
        path = self.path_for(chunk, model)
        path.parent.mkdir(parents=True, exist_ok=True)
        frame.to_parquet(path, index=False)
        log.info("cached %s %s (%d rows) -> %s", model, chunk.label, len(frame), path)

    def read(self, chunk: MonthChunk, model: str) -> pd.DataFrame:
        return pd.read_parquet(self.path_for(chunk, model))

    def load_all(self, chunks: Sequence[MonthChunk], model: str) -> pd.DataFrame:
        frames = [self.read(c, model) for c in chunks if self.has(c, model)]
        if not frames:
            return empty_frame()
        return pd.concat(frames, ignore_index=True)
