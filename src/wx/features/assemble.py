"""Assemble THE feature table. One table, one row per hour, two target columns.

This replaces an earlier two-table design (a day-before table and a day-of
table with different row shapes). The single table is not a merge of those two
-- it is one feature definition evaluated hourly, where each row serves both
targets because the features a row may causally see do not depend on which day
is being predicted:

    tmax_f_today      the official CLI maximum for the row's OWN local day
    tmax_f_tomorrow   the official CLI maximum for the NEXT local day

Both come only from stage 3's CLI table (CLAUDE.md rule 1). Nothing here ever
derives a target from `tmpf_max`, a forecast `txn`, or a running max -- those
are features, they sit in the same frame as the labels, and that is exactly why
`validate.assert_labels_are_cli` re-checks both columns on every build.

CLAUDE.md rule 8, and why this shape satisfies it more cleanly than two tables
did: there is ONE feature set, reused, not two column sets stitched together.
The forecast columns for the two targets are the same fields from the same
product under the same availability rule, and both are populated on
essentially every row -- asserted, not assumed.

NO ROW IS FILTERED BY HOUR. An early-morning row is a legitimate input for both
targets: trailing observations and an issued forecast are informative however
little of the target day has materialised. The only cut applied is decision
(c)'s coverage cut, which is a data-integrity rule and is hour-neutral by
measurement.
"""

from __future__ import annotations

import pandas as pd

from ..config import Config
from .config import FeaturesConfig
from . import forecast as fcast
from . import observed as obs
from . import triggers

TARGETS = {"today": "target_today", "tomorrow": "target_tomorrow"}

KEY_COLUMNS = ["local_day", "hour_lst", "cutoff", "target_today", "target_tomorrow"]
LABEL_COLUMNS = ["tmax_f_today", "label_product_today",
                 "tmax_f_tomorrow", "label_product_tomorrow"]


def _attach_labels(rows: pd.DataFrame, labels: pd.DataFrame) -> pd.DataFrame:
    """The official CLI daily max for each target day. The ONLY label source."""
    lookup = labels.set_index("local_day")
    out = rows.copy()
    for name, column in TARGETS.items():
        out[f"tmax_f_{name}"] = out[column].map(lookup["tmax_f"])
        out[f"label_product_{name}"] = out[column].map(lookup["product"])
    return out


def build(observed_series: pd.DataFrame, forecasts: pd.DataFrame, labels: pd.DataFrame,
          cfg: Config, fcfg: FeaturesConfig) -> tuple[pd.DataFrame, dict]:
    rows = triggers.hourly_cutoffs(cfg, fcfg)
    built = len(rows)
    # The grid must reach the newest boundary any row will read, or that row
    # inherits an older bin's trailing windows -- see `obs.summarise_grid`.
    through = obs.visible_bound(rows["cutoff"], cfg, fcfg)
    grid = obs.summarise_grid(observed_series, cfg, fcfg, through=through.max())

    rows = obs.attach(rows, observed_series, grid, cfg, fcfg)
    completed = fcast.completed_at(forecasts, fcfg)
    for name, column in TARGETS.items():
        prefix = f"fcst_{name}"
        rows = fcast.attach_daily_max(rows, forecasts, completed, column, prefix, fcfg)
        rows = fcast.attach_rest_of_day(rows, forecasts, completed, column, prefix, fcfg)
    rows = _attach_labels(rows, labels)

    counts = {"rows_built": built}
    # A row is kept when it has an observation history and a forecast for BOTH
    # targets. A row missing ONE label is still kept: it remains a valid
    # training example for the other target, and dropping it would discard good
    # rows for the target that does have a label. The per-target usable counts
    # are reported instead (CLAUDE.md rule 7 -- report, do not silently remove).
    usable = rows["obs_bin"].notna()
    for name in TARGETS:
        usable &= rows[f"fcst_{name}_issue_time"].notna()
        counts[f"no_forecast_{name}"] = int(rows[f"fcst_{name}_issue_time"].isna().sum())
    counts["no_observation"] = int(rows["obs_bin"].isna().sum())
    kept = rows[usable].copy()

    # A row missing ONE label is kept (still trains the other target); a row
    # missing BOTH trains nothing and is dropped -- it happens when both target
    # days are absent from the CLI table, e.g. a run of consecutive missing
    # days. Dropped here rather than left for every downstream consumer to
    # remember to filter; the count is reported (CLAUDE.md rule 7).
    both_unlabelled = kept["tmax_f_today"].isna() & kept["tmax_f_tomorrow"].isna()
    counts["no_label_either_target"] = int(both_unlabelled.sum())
    kept = kept[~both_unlabelled].copy()

    for name in TARGETS:
        counts[f"labelled_{name}"] = int(kept[f"tmax_f_{name}"].notna().sum())
    counts["rows_kept"] = len(kept)

    feature_columns = [c for c in kept.columns if c not in KEY_COLUMNS + LABEL_COLUMNS]
    kept = kept[KEY_COLUMNS + sorted(feature_columns) + LABEL_COLUMNS]
    return kept.sort_values("cutoff").reset_index(drop=True), counts


def apply_coverage_cut(rows: pd.DataFrame, fcfg: FeaturesConfig) -> pd.DataFrame:
    """Filter to training rows per decision (c). Confirmed at >= 50%, session 5.

    Target-independent by construction: coverage measures the trailing 24h of
    observations a row may see, which does not depend on which day is being
    predicted. The same rows therefore serve both targets, and the cut cannot
    silently favour one -- re-verified per target on every build.
    """
    threshold = fcfg.require_coverage_cut()
    return rows[rows["obs_coverage_24h"] >= threshold].copy()


def write(frame: pd.DataFrame, path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_parquet(path, index=False)
