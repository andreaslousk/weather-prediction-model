"""Stage 6 diagnostics: reproduce the locked stage-5 models and hand back
per-row predictive summaries for TRAIN and VAL only.

Nothing is tuned or re-split: config, split, predictors, complete-case rule,
train-only categories and fit kwargs are exactly `scripts/train_model.py`'s.
Test rows are filtered out BEFORE any prediction is made, so they are never
scored here.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from ..config import load_config
from . import features, missing, ordinal, splits
from .config import load_model_config

TARGETS = ("today", "tomorrow")
SCORED_SPLITS = ("train", "val")  # test is deliberately absent
FIT_KWARGS = {"method": "lbfgs", "maxiter": 8000, "disp": False}  # train_model.py defaults


def _cdf_at(proba: np.ndarray, categories: np.ndarray, y: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(P(Y <= y-1), P(Y <= y)) per row. A label outside the model's category
    range gets 0 below the range and 1 above it (the model puts no mass there)."""
    cum = np.concatenate([np.zeros((len(proba), 1)), np.cumsum(proba, axis=1)], axis=1)
    hi = cum[np.arange(len(y)), np.searchsorted(categories, y, side="right")]
    lo = cum[np.arange(len(y)), np.searchsorted(categories, y, side="left")]
    return lo, hi


def scored_predictions(target: str, config_path=None) -> pd.DataFrame:
    """One row per complete-case train/val row for `target`'s model."""
    cfg = load_config(config_path) if config_path else load_config()
    mcfg = load_model_config(config_path) if config_path else load_model_config()
    frame = pd.read_parquet(cfg.processed_dir / f"{cfg.station.id}_features_hourly.parquet")
    table_columns = frame.columns.tolist()
    frame["split"] = splits.assign(frame["local_day"], mcfg)

    target_col = f"tmax_f_{target}"
    predictors = features.predictors_for(target, table_columns)
    complete, _ = missing.complete_cases(frame, target_col, predictors)
    complete = complete[complete["split"].isin(SCORED_SPLITS)]  # drop test before any predict
    train = complete[complete["split"] == "train"]
    categories = ordinal.category_range(train[target_col])
    fitted = ordinal.fit(train, predictors, target_col, categories, mcfg, **FIT_KWARGS)
    if fitted.result.mle_retvals.get("warnflag") != 0:
        raise RuntimeError(f"{target} model did not converge (warnflag != 0)")

    cats = np.array(categories)
    proba = ordinal.predict_proba(fitted, complete)
    y = complete[target_col].astype(int).to_numpy()
    cdf_lo, cdf_hi = _cdf_at(proba, cats, y)
    return pd.DataFrame({
        "split": complete["split"].astype(str).to_numpy(),
        "local_day": complete["local_day"].to_numpy(),
        "y": y,
        "expected": proba @ cats,
        "mode": cats[np.argmax(proba, axis=1)],
        "baseline": complete[f"fcst_{target}_txn_f"].to_numpy(),
        "cdf_lo": cdf_lo,   # P(Y <= y-1)
        "cdf_hi": cdf_hi,   # P(Y <= y)
    }, index=complete.index)
