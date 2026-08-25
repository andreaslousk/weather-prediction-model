"""What a row is allowed to see. The single causality boundary for stage 4.

CLAUDE.md rule 4: no row or feature may carry information from after its own
timestamp. Everything in this stage routes through here so that rule has one
implementation to audit rather than one per feature function.

Two distinct boundaries, and conflating them is the classic leak:

OBSERVATIONS -- a stage-1 bin is left-labelled and LEFT-CLOSED. The bin stamped
    14:00 covers [14:00, 14:30), so it is not complete, and not knowable, until
    14:30. A row whose cutoff is 14:00 may read bins stamped up to 13:30. That
    is `observation_lag_bins` (>= 1, enforced at config load).

FORECASTS -- a forecast row is knowable once its run has been issued, so the
    test is on `issue_time`, never on `target_time`. `target_time` is by
    construction in the future of `issue_time` (rule 6 asserts lead > 0), which
    is exactly why filtering on the wrong one leaks the answer.

A NOTE ON ARCHIVE LAG, deliberate. Stage 1's archive trails real time by
18-36h and the MOS archive by ~5h, but those are properties of *these training
sources*, not of the information itself: an observation exists once its bin
closes, and a forecast exists once its cycle is issued. This stage models the
information boundary, not the archive's delivery delay. CLAUDE.md rule 10 --
every archive here is a training source and no real-time path exists, so there
is no live feed whose latency these cutoffs would have to match.
"""

from __future__ import annotations

import pandas as pd

from ..config import Config


def observation_cutoff(cutoff: pd.Timestamp, cfg: Config, lag_bins: int) -> pd.Timestamp:
    """Latest stage-1 bin LABEL knowable at `cutoff`.

    A bin stamped `t` closes at `t + bin`, so it is knowable at `cutoff` only
    when `t + lag_bins * bin <= cutoff`. Returned as the inclusive upper bound
    on the bin label, so callers can slice `series.loc[:bound]` directly.
    """
    return cutoff - lag_bins * pd.Timedelta(cfg.resample.bin)


def visible_observations(
    observed: pd.DataFrame, cutoff: pd.Timestamp, cfg: Config, lag_bins: int
) -> pd.DataFrame:
    """The slice of stage 1 a row at `cutoff` may read. Never reaches forward."""
    return observed.loc[: observation_cutoff(cutoff, cfg, lag_bins)]


def visible_forecasts(
    forecasts: pd.DataFrame, cutoff: pd.Timestamp, min_age_hours: float
) -> pd.DataFrame:
    """Forecast rows already issued at `cutoff`.

    Strict `<`: a run stamped exactly at the cutoff instant has not been
    transmitted yet at that instant. `min_age_hours` shifts the boundary
    earlier still; it exists because the archive records the CYCLE time, not
    the transmission time (CLAUDE.md rule 6 -- record the resolution a source
    actually gives rather than inventing precision it does not).
    """
    latest_issue = cutoff - pd.Timedelta(hours=min_age_hours)
    return forecasts[forecasts["issue_time"] < latest_issue]


def assert_causal(frame: pd.DataFrame, cutoff_col: str, checks: dict[str, str]) -> None:
    """Fail loudly if any row carries a source timestamp at or after its cutoff.

    `checks` maps a timestamp column to the comparison it must satisfy:
    `"lt"` (strictly before the cutoff) or `"le"` (at or before it). Called on
    every build rather than trusted from the construction, because a feature
    that peeks forward invalidates every backtest built on it and does not
    otherwise announce itself.
    """
    for column, how in checks.items():
        if column not in frame.columns:
            continue
        present = frame[frame[column].notna()]
        if present.empty:
            continue
        bad = (present[column] >= present[cutoff_col]) if how == "lt" \
            else (present[column] > present[cutoff_col])
        if bad.any():
            example = present[bad].iloc[0]
            raise AssertionError(
                f"CAUSALITY VIOLATION (CLAUDE.md rule 4): {bad.sum():,} rows have "
                f"{column} {'>=' if how == 'lt' else '>'} {cutoff_col}. "
                f"First: {column}={example[column]}, {cutoff_col}={example[cutoff_col]}"
            )
