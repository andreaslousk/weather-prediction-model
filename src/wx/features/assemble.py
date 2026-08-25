"""Assemble the two feature tables. Same sources, same columns, two cutoffs.

The label is attached last and comes only from stage 3's CLI table
(CLAUDE.md rule 1). Nothing in this module ever derives a target from
`tmpf_max`, a forecast `txn`, or a running max -- those are features here and
they sit in the same frame as the label, which is exactly why the rule is
restated at the one place they meet.

CLAUDE.md rule 8: a row survives only if all three sources have something for
it -- an observation history, an issued forecast for the target day, and an
official label. A row missing any of those is dropped rather than emitted with
structural nulls that a later reader cannot distinguish from real missingness.
The counts are reported on every build.

NO COVERAGE CUT IS APPLIED HERE. Open decision (c) is unresolved, so every row
is emitted with `obs_coverage_24h` measured and nothing is filtered on it.
"""

from __future__ import annotations

import pandas as pd

from ..config import Config
from .config import FeaturesConfig
from . import forecast as fcast
from . import observed as obs
from . import triggers

LABEL_COLUMN = "tmax_f"

# Column order of the delivered tables. Both tables carry the same feature
# columns; only `trigger` and `cutoff_hour_lst` differ, and both describe the
# cutoff rather than the data.
KEY_COLUMNS = ["target_local_day", "cutoff", "run_local_day", "trigger"]
LABEL_COLUMNS = ["tmax_f", "label_product"]


def _attach_label(rows: pd.DataFrame, labels: pd.DataFrame) -> pd.DataFrame:
    """The official CLI daily max for the target day. The ONLY label source."""
    lookup = labels.set_index("local_day")
    rows = rows.copy()
    rows["tmax_f"] = rows["target_local_day"].map(lookup["tmax_f"])
    rows["label_product"] = rows["target_local_day"].map(lookup["product"])
    return rows


def _finalise(rows: pd.DataFrame, cfg: Config, fcfg: FeaturesConfig,
              extra_keys: list[str]) -> tuple[pd.DataFrame, dict]:
    before = len(rows)
    has_forecast = rows["fcst_issue_time"].notna()
    has_label = rows[LABEL_COLUMN].notna()
    has_observation = rows["obs_bin"].notna()
    kept = rows[has_forecast & has_label & has_observation].copy()

    dropped = {
        "rows_built": before,
        "no_forecast": int((~has_forecast).sum()),
        "no_label": int((~has_label).sum()),
        "no_observation": int((~has_observation).sum()),
        "rows_kept": len(kept),
    }

    feature_columns = [
        c for c in kept.columns
        if c not in KEY_COLUMNS + LABEL_COLUMNS + extra_keys
    ]
    ordered = KEY_COLUMNS + extra_keys + sorted(feature_columns) + LABEL_COLUMNS
    kept = kept[ordered].sort_values(["target_local_day", "cutoff"]).reset_index(drop=True)
    return kept, dropped


def build_day_before(observed_series: pd.DataFrame, forecasts: pd.DataFrame,
                     labels: pd.DataFrame, cfg: Config,
                     fcfg: FeaturesConfig) -> tuple[pd.DataFrame, dict]:
    grid = obs.summarise_grid(observed_series, cfg, fcfg)
    cutoffs = triggers.day_before_cutoffs(observed_series, forecasts, cfg, fcfg)
    rows = obs.attach(cutoffs, observed_series, grid, cfg, fcfg)
    rows = fcast.attach(rows, forecasts, fcfg)
    rows = fcast.attach_rest_of_day(rows, forecasts, fcfg)
    rows = _attach_label(rows, labels)
    return _finalise(rows, cfg, fcfg, extra_keys=[])


def build_day_of(observed_series: pd.DataFrame, forecasts: pd.DataFrame,
                 labels: pd.DataFrame, cfg: Config,
                 fcfg: FeaturesConfig) -> tuple[pd.DataFrame, dict]:
    grid = obs.summarise_grid(observed_series, cfg, fcfg)
    target_days = pd.DatetimeIndex(labels["local_day"].sort_values().unique())
    cutoffs = triggers.day_of_cutoffs(target_days, cfg, fcfg)
    rows = obs.attach(cutoffs, observed_series, grid, cfg, fcfg)
    rows = fcast.attach(rows, forecasts, fcfg)
    rows = fcast.attach_rest_of_day(rows, forecasts, fcfg)
    rows = _attach_label(rows, labels)
    return _finalise(rows, cfg, fcfg, extra_keys=["cutoff_hour_lst"])


def apply_coverage_cut(rows: pd.DataFrame, fcfg: FeaturesConfig) -> pd.DataFrame:
    """Filter to training rows. RAISES while open decision (c) is unresolved.

    Kept separate from the build on purpose: the tables are complete and
    measured without it, so resolving (c) later is a filter over an existing
    table, not a rebuild.
    """
    threshold = fcfg.require_coverage_cut()
    return rows[rows["obs_coverage_24h"] >= threshold].copy()


def write(frame: pd.DataFrame, path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_parquet(path, index=False)
