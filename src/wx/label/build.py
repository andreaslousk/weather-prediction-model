"""Raw CLI year-records -> the labels table.

THE LABEL. `tmax_f` is the official NWS Daily Climate Report daily maximum --
per CLAUDE.md rule 1, this is the ONLY acceptable source for the daily-high
label. Nothing here derives it from an observation series or a forecast.

Only the fields needed to identify and trust the label are promoted here:
`local_day`, `tmax_f`, `station`, and `issue_time_utc` (when the bulletin that
carries it was published, parsed from the `product` id). Everything else CLI
reports -- low temp, precip, snow, wind, sky cover, records and normals -- is
an ANTICIPATED WIDENING left in the raw JSON, not a judgement that it is
unneeded: it is feature-shaped, and this stage's job is the label, not
features (see docs/label_extraction.md and the kickoff's scope boundary).
Widening is a `--no-fetch` replay of `cli_parse.parse_cli_json` away.

Nothing is filled, interpolated, or substituted. A day CLI reports as missing
(`"M"`) stays null and gets reported, same as every other stage's QC.
"""

from __future__ import annotations

import logging
from datetime import date
from typing import Any

import pandas as pd

from .cache import LabelRawCache
from .config import LabelConfig
from .year_chunks import year_chunks

log = logging.getLogger(__name__)

OUTPUT_COLUMNS = ("local_day", "station", "tmax_f", "issue_time_utc", "product")

# CLI reports a genuine missing day as the string "M" rather than a JSON null.
# Coerced to NaN here -- never filled -- exactly like stage 1's MISSING_TOKENS.
_MISSING_TOKEN = "M"


def _records_to_frame(records: list[dict[str, Any]]) -> pd.DataFrame:
    frame = pd.DataFrame.from_records(
        records, columns=["valid", "station", "high", "product"]
    )
    frame["local_day"] = pd.to_datetime(frame["valid"]).dt.normalize()
    frame["tmax_f"] = pd.to_numeric(
        frame["high"].replace(_MISSING_TOKEN, pd.NA), errors="coerce"
    )
    # product is "<YYYYMMDDHHMM>-<WFO>-<AFOS>-<PIL>"; the leading 12 digits are
    # the bulletin's UTC issue time. Parsed here (not left as an opaque string)
    # because it is what `validate.report_timing` uses to corroborate the
    # local-standard-day boundary CLI already applies -- see Gate 0.
    frame["issue_time_utc"] = pd.to_datetime(
        frame["product"].str.slice(0, 12), format="%Y%m%d%H%M", utc=True, errors="coerce"
    )
    return frame[list(OUTPUT_COLUMNS)]


def build_labels(lcfg: LabelConfig, start: date, end: date) -> pd.DataFrame:
    cache = LabelRawCache(lcfg)
    chunks = list(year_chunks(start, end))
    records = cache.load_all(chunks)
    if not records:
        raise ValueError("no cached label data -- run the backfill first")

    frame = _records_to_frame(records)
    frame = frame[
        (frame.local_day >= pd.Timestamp(start)) & (frame.local_day <= pd.Timestamp(end))
    ]
    frame = frame.sort_values("local_day", kind="stable").reset_index(drop=True)

    dupes = frame.local_day.duplicated().sum()
    if dupes:
        raise ValueError(
            f"{dupes} duplicate local_day value(s) in the labels table -- CLI's "
            f"JSON service was expected to return one settled record per day "
            f"(verified in docs/label_extraction.md Gate 0); investigate before "
            f"trusting this table rather than silently deduping."
        )

    log.info("%d label rows built, %s..%s", len(frame), start, end)
    return frame


def write(frame: pd.DataFrame, path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_parquet(path, index=False)
    log.info("wrote %d rows -> %s", len(frame), path)
