"""Immutable on-disk cache of raw CLI pulls.

Layout:  data/raw/label/<station_id>/cli/<YYYY>.json

One file per year, holding exactly the response body the endpoint returned --
not reparsed into parquet; see `cli_parse.py` for why. Files here are never
edited in place; every derivation is replayable from them without touching the
network.
"""

from __future__ import annotations

import logging
from typing import Any, Sequence

from .cli_parse import parse_cli_json
from .config import LabelConfig
from .year_chunks import YearChunk

log = logging.getLogger(__name__)


class LabelRawCache:
    def __init__(self, cfg: LabelConfig) -> None:
        self.cfg = cfg
        self.directory = cfg.raw_station_dir

    def path_for(self, chunk: YearChunk):
        return self.directory / f"{chunk.label}.json"

    def has(self, chunk: YearChunk) -> bool:
        return self.path_for(chunk).exists()

    def write(self, chunk: YearChunk, text: str) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        path = self.path_for(chunk)
        path.write_text(text)
        records = parse_cli_json(text)
        log.info("cached %s (%d day-records) -> %s", chunk.label, len(records), path)

    def read(self, chunk: YearChunk) -> list[dict[str, Any]]:
        return parse_cli_json(self.path_for(chunk).read_text())

    def load_all(self, chunks: Sequence[YearChunk]) -> list[dict[str, Any]]:
        """Concatenate every cached chunk's day-records into one list."""
        records: list[dict[str, Any]] = []
        for chunk in chunks:
            if self.has(chunk):
                records.extend(self.read(chunk))
        return records
