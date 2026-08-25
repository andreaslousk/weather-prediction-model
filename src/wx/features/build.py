"""Assemble one model's feature table.

Rule 8, intersection not union, applies twice here and in different ways:

  * ACROSS NBM MODELS -- only fields both NBS and NBE carry reach the table's
    forecast block (enforced upstream in `wx.forecast.build.VALUE_COLUMNS`).
  * ACROSS THE TWO FEATURE TABLES -- they deliberately do NOT share a schema.
    The day-of table has `today_*` columns the day-before table cannot causally
    have, and forcing a common schema would fill the day-before table with
    structural nulls that are indistinguishable from missing values. Two tables,
    each carrying only what its own cutoff permits.

The build DROPS NOTHING. Gate (c)'s coverage threshold is emitted as
`coverage_ok` and applied at training time, so changing it needs no rebuild and
no day ever vanishes without appearing in a report.
"""

from __future__ import annotations

import logging

import pandas as pd

from ..config import Config
from . import forecast as fc_features
from . import labels as label_features
from . import observed as obs_features
from .config import FeatureConfig
from .windows import DAY_BEFORE, DAY_OF, cutoffs

log = logging.getLogger(__name__)

NBM_MODELS = ("NBS", "NBE")


def build(model: str, obs: pd.DataFrame, forecasts: pd.DataFrame,
          labels: pd.DataFrame, cfg: Config, fcfg: FeatureConfig) -> pd.DataFrame:
    days = pd.date_range(cfg.date_range.start, cfg.date_range.end, freq="D")
    days.name = "local_day"
    cutoff = cutoffs(days, cfg.station, model, fcfg.day_of_cutoff_local_hour)
    peak = (fcfg.peak_start, fcfg.peak_end)

    obs_ready = obs_features.prepare(obs, cfg)
    fc_ready = fc_features.prepare(forecasts, cfg)

    out = pd.DataFrame(index=days)
    out.index.name = "local_day"
    out["model"] = model
    out["cutoff_utc"] = cutoff

    # --- observed lags: complete before either cutoff -----------------------
    daily = obs_features.daily(obs_ready, cfg, peak)
    out = out.join(obs_features.lags(daily, days, fcfg.observed_lag_days))

    # --- the coverage window gate (c) is measured on -------------------------
    if model == DAY_BEFORE:
        # Day D contributes nothing. The observed window IS day D-1.
        out["coverage_frac"] = out["lag1_coverage_frac"]
        out["coverage_n_bins"] = out["lag1_n_bins"]
        from_hour = peak[0]
    else:
        partial = obs_features.partial(obs_ready, cfg, peak,
                                       fcfg.day_of_cutoff_local_hour)
        out = out.join(partial.reindex(days))
        out["coverage_frac"] = out["today_coverage_frac"]
        out["coverage_n_bins"] = out["today_n_bins"]
        from_hour = fcfg.day_of_cutoff_local_hour

    out["coverage_frac"] = out["coverage_frac"].fillna(0.0)
    out["coverage_n_bins"] = out["coverage_n_bins"].fillna(0).astype(int)
    out["coverage_ok"] = out["coverage_frac"] >= fcfg.min_coverage_frac

    # --- forecast block ------------------------------------------------------
    for nbm in NBM_MODELS:
        out = out.join(fc_features.txn_max(fc_ready, cutoff, nbm))
        out = out.join(fc_features.txn_max_previous(fc_ready, cutoff, nbm))
        suffix = nbm.lower()
        out[f"fc_txn_delta_{suffix}"] = (
            out[f"fc_txn_{suffix}"] - out[f"fc_txn_prev_{suffix}"]
        )
    # Cross-model disagreement: a cheap, honest uncertainty signal that does not
    # assume the normality NBM's `tsd`/`xnd` spreads do.
    out["fc_txn_spread_models"] = out["fc_txn_nbs"] - out["fc_txn_nbe"]

    peak_block = fc_features.hourly_peak(fc_ready, cutoff, "NBS", peak, from_hour)
    out = out.join(peak_block.reindex(days) if not peak_block.empty else peak_block)

    # --- label and the causal previous-day label -----------------------------
    out = out.join(label_features.target(labels, days))
    out = out.join(label_features.previous_label(labels, days, cutoff, lag=1))

    log.info("%s: %d rows, %d columns", model, len(out), out.shape[1])
    return out.reset_index()


def build_all(obs, forecasts, labels, cfg, fcfg) -> dict[str, pd.DataFrame]:
    return {m: build(m, obs, forecasts, labels, cfg, fcfg)
            for m in (DAY_BEFORE, DAY_OF)}


def path_for(model: str, cfg: Config, fcfg: FeatureConfig):
    """Output path. The day-of table names its cutoff, because the table is only
    meaningful with respect to one -- rebuilding at a different hour must not
    silently overwrite a table built at another."""
    station = cfg.station.id
    if model == DAY_BEFORE:
        return cfg.processed_dir / f"{station}_features_day_before.parquet"
    hour = fcfg.day_of_cutoff_local_hour
    return cfg.processed_dir / f"{station}_features_day_of_{hour:02d}lst.parquet"


def write(frame: pd.DataFrame, path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_parquet(path, index=False)
    log.info("wrote %d rows -> %s", len(frame), path)
