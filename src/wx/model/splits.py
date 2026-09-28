"""Chronological, day-keyed train/val/test split.

Keyed on each row's OWN `local_day` (the cutoff day), never on the row
directly -- 24 hourly rows share a day, and splitting by row would put
near-duplicate rows of the same day on both sides of the boundary. The same
boundary applies to both targets: nothing from a later day informs an earlier
one, and a `tomorrow` row's target date landing just past a boundary is not
leakage -- the label is a supervised outcome for that row, never a feature
seen by any other row.
"""

from __future__ import annotations

import pandas as pd

from .config import ModelConfig

SPLIT_ORDER = ("train", "val", "test")


def assign(local_day: pd.Series, mcfg: ModelConfig) -> pd.Series:
    train_end = pd.Timestamp(mcfg.split.train_end)
    val_end = pd.Timestamp(mcfg.split.val_end)
    out = pd.Series("test", index=local_day.index, dtype="object")
    out[local_day <= val_end] = "val"
    out[local_day <= train_end] = "train"
    return pd.Categorical(out, categories=SPLIT_ORDER, ordered=True)
