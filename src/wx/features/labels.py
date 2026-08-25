"""Attaching the label, and the one label-derived feature that is causal.

THE TARGET is `tmax_f` from `data/processed/KNYC_labels.parquet` -- the official
CLI daily maximum, and nothing else (rule 1). No fallback exists in this module:
if a day has no CLI label the row carries a null target and is reported, never
backfilled from `tmpf_max` or `txn`.

A CAUSALITY TRAP WORTH THE SEPARATE MODULE. Yesterday's high is an obvious
feature -- but the CLI bulletin reporting it is transmitted about 1.35h AFTER
the local standard midnight that closes the day it describes. So at the
DAY-BEFORE model's cutoff (that very midnight) day D-1's label does not exist
yet, while at the DAY-OF model's noon cutoff it does. Rather than trusting that
timing distribution, `previous_label` compares each bulletin's real
`issue_time_utc` against the row's own cutoff and nulls the ones that had not
been transmitted. That makes the difference between the two models a measured
property of the data, not an assumption about a median.
"""

from __future__ import annotations

import pandas as pd

from .windows import before

TARGET = "tmax_f"


def target(labels: pd.DataFrame, days: pd.DatetimeIndex) -> pd.DataFrame:
    """The label for each target day, plus the bulletin that carried it."""
    indexed = labels.set_index("local_day")
    out = pd.DataFrame(index=days)
    out.index.name = "local_day"
    out[TARGET] = indexed[TARGET].reindex(days)
    out["label_issue_time_utc"] = indexed["issue_time_utc"].reindex(days)
    out["label_product"] = indexed["product"].reindex(days)
    return out


def previous_label(labels: pd.DataFrame, days: pd.DatetimeIndex,
                   cutoff: pd.Series, lag: int = 1) -> pd.DataFrame:
    """Day D-`lag`'s CLI maximum, but only where it was published before cutoff.

    Returns the value alongside `prev_label_available`, so "not yet transmitted"
    is distinguishable from "no bulletin exists for that day" -- both are null in
    the value column, and they are not the same fact.
    """
    indexed = labels.set_index("local_day")
    wanted = days - pd.Timedelta(days=lag)
    value = indexed[TARGET].reindex(wanted)
    issued = indexed["issue_time_utc"].reindex(wanted)
    value.index = days
    issued.index = days

    in_hand = issued.notna() & before(issued, cutoff)
    out = pd.DataFrame(index=days)
    out.index.name = "local_day"
    out[f"prev{lag}_label_tmax_f"] = value.where(in_hand)
    out[f"prev{lag}_label_available"] = in_hand
    return out
