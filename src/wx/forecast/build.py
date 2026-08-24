"""Raw NBM months -> the keyed forecasts table.

Every row is an as-issued forecast: it carries the run that produced it, the
time it is valid for, and the gap between them. Nothing here fills, smooths or
substitutes a value, and no row is created that the archive did not return.

Units are degrees Fahrenheit throughout, unconverted -- NBM ships whole-degree
Fahrenheit integers, so there is no conversion step and no precision to lose.
See docs/forecast_extraction.md for why F is canonical.
"""

from __future__ import annotations

import logging
from datetime import date
from typing import List

import pandas as pd

from ..chunks import month_chunks
from ..config import Config
from .cache import ForecastRawCache
from .config import ForecastConfig
from .keys import KEY_COLUMNS, add_keys

log = logging.getLogger(__name__)

# The intersection of what NBS and NBE both carry. A union would add columns
# that are structurally absent for one model, making "this model never had this
# field" indistinguishable from "this value is missing".
#
# WIDENED IN SESSION 5 (feature engineering), which is the session stage 2
# anticipated: sky cover, wind, solar and precipitation were always in the raw
# layer, left out of the derived table only to avoid structurally-null columns.
# Verified across all 72 cached raw months that both NBS and NBE carry every
# name below, so the intersection property is preserved -- `vis`, `cig`, `p06`
# and `t03` are deliberately still excluded because they are NBS-only and would
# reintroduce exactly the union problem this tuple exists to prevent.
#
# Paid for by the immutable raw layer: this was a `--no-fetch` replay, no
# network, no raw file touched, and every pre-existing value byte-identical.
VALUE_COLUMNS = (
    "tmp", "tsd", "txn", "xnd", "dpt", "dsd",
    # Widened: clear-and-calm versus overcast-and-windy is a strong signal for
    # a daily maximum, and `sol` (solar radiation) is the most direct driver.
    "sky", "wsp", "wdr", "gst", "sol", "p12", "q12",
)

OUTPUT_COLUMNS = (
    "issue_time",
    "target_time",
    "lead_hours",
    "model",
    "member",
    "station",
    "target_local_day",
    "txn_kind",
    *VALUE_COLUMNS,
)


def build_forecasts(cfg: Config, fcfg: ForecastConfig,
                    start: date | None = None, end: date | None = None) -> pd.DataFrame:
    start = start or cfg.date_range.start
    end = end or cfg.date_range.end
    cache = ForecastRawCache(fcfg)
    chunks = list(month_chunks(start, end))

    frames: List[pd.DataFrame] = []
    for model in fcfg.nbm.models:
        raw = cache.load_all(chunks, model)
        if raw.empty:
            log.warning("%s: no cached months for %s..%s", model, start, end)
            continue
        # Check the raw frame BEFORE keying it. `add_keys` reads `txn`
        # directly, so keying a month that lacks it raises an opaque
        # AttributeError and this guard never fires -- which is exactly the
        # case it was written for (a month the archive returned empty).
        missing = [c for c in VALUE_COLUMNS if c not in raw.columns]
        if missing:
            raise ValueError(
                f"{model}: cached raw is missing {missing}. An empty month "
                f"reaches here as a header-only frame; re-fetch that month or "
                f"narrow the range rather than keying it."
            )
        keyed = add_keys(raw, cfg.station, model)
        frames.append(keyed[list(OUTPUT_COLUMNS)])
        log.info("%s: %d rows keyed", model, len(keyed))

    if not frames:
        raise ValueError("no cached forecast data -- run the backfill first")

    out = pd.concat(frames, ignore_index=True)
    # Stable sort: transmission order within a cycle is the file order, and
    # `dedupe` relies on the later transmission still being the later row.
    out = out.sort_values(
        ["model", "issue_time", "target_time"], kind="stable"
    ).reset_index(drop=True)
    return dedupe(out)


def dedupe(frame: pd.DataFrame) -> pd.DataFrame:
    """Collapse re-transmitted cycles. Two cases, handled differently.

    The IEM archive holds two transmissions of a few cycles (2023-06-18 01Z
    NBE; 2025-10-14 07Z NBS and NBE). For 46 of 50 affected keys both copies are
    identical across every carried column, so collapsing them loses nothing.
    For 4 keys the copies disagree by exactly 1 degF, which is a corrected
    bulletin rather than corruption.

    THE LATER TRANSMISSION IS KEPT for those 4. It is a CORRECTED bulletin and
    therefore may not be what was actually on the wire at trade time -- at 4
    rows in 201,495 that is immaterial, but the convention is recorded here
    rather than left to be inferred.
    """
    before = len(frame)
    exact = frame.drop_duplicates(keep="first")
    after_exact = len(exact)
    out = exact.drop_duplicates(subset=list(KEY_COLUMNS), keep="last")
    if before != len(out):
        log.info(
            "dedupe: %d exact duplicate row(s) dropped, %d corrected-bulletin "
            "row(s) superseded by a later transmission (%d -> %d rows)",
            before - after_exact, after_exact - len(out), before, len(out),
        )
    return out.reset_index(drop=True)


def write(frame: pd.DataFrame, path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_parquet(path, index=False)
    log.info("wrote %d rows -> %s", len(frame), path)
