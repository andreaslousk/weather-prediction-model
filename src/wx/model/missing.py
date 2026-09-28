"""Complete-case row selection for one target's predictor set.

Gate confirmed session 7 (CLAUDE.md rule 11 "dropping rows"): rule 7 bans
filling/imputing a missing feature value, and narrowing which columns are
included is this session's out-of-scope pruning step -- so dropping any row
with a null predictor is the only rule-7-compliant option left. Counts are
reported, never silently absorbed (same convention as
`wx.features.assemble.build`).
"""

from __future__ import annotations

from typing import Sequence

import pandas as pd


def complete_cases(frame: pd.DataFrame, target: str, predictors: Sequence[str]) -> tuple[pd.DataFrame, dict]:
    labelled = frame[frame[target].notna()].copy()
    complete = labelled.dropna(subset=list(predictors)).copy()
    counts = {
        "labelled": len(labelled),
        "dropped_missing_predictor": len(labelled) - len(complete),
        "kept": len(complete),
    }
    return complete, counts
