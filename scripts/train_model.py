#!/usr/bin/env python
"""Stage 5, increment 1: the smallest working pipeline for the two ordinal
models -- load -> split -> fit -> basic eval. Two SEPARATE models, one per
target; never a combined/multi-output model.

    python scripts/train_model.py                 # both models
    python scripts/train_model.py --target today   # one model only

Reads only the stage 4b feature table -- fetches nothing, derives nothing
upstream. No tuning, no diagnostics beyond MAE/QWK, no extra views: those are
explicitly out of scope for this increment (docs/STATE.md, stage-5 kickoff).

TEST IS NOT TOUCHED THIS INCREMENT. Only train/val are reported -- test stays
held out until the pipeline is past its first pass, so later increments
(tuning, diagnostics) can't accidentally leak information from repeated looks.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from wx.config import load_config  # noqa: E402
from wx.model import evaluate, features, missing, ordinal, splits  # noqa: E402
from wx.model.config import load_model_config  # noqa: E402

TARGETS = ("today", "tomorrow")


def run_one(frame: pd.DataFrame, target: str, table_columns: list[str], mcfg,
            fit_kwargs: dict, eval_test: bool = False) -> None:
    target_col = f"tmax_f_{target}"
    predictors = features.predictors_for(target, table_columns)
    print(f"\n=== {target} model: {len(predictors)} predictors ===")

    complete, counts = missing.complete_cases(frame, target_col, predictors)
    print(f"rows: labelled={counts['labelled']:,} "
          f"dropped(missing predictor)={counts['dropped_missing_predictor']:,} "
          f"kept={counts['kept']:,}")

    train = complete[complete["split"] == "train"]
    val = complete[complete["split"] == "val"]
    test_note = "test=" + f"{(complete['split'] == 'test').sum():,} (EVALUATED, one time)" \
        if eval_test else "test held out this increment"
    print(f"train={len(train):,} val={len(val):,} {test_note}")

    # Categories = whatever TRAIN actually observed (see ordinal.category_range
    # docstring) -- val/test rows outside train's range are still scored
    # normally, they just fall outside what the model was fit to distinguish.
    categories = ordinal.category_range(train[target_col])
    val_outside = (~val[target_col].astype(int).isin(categories)).sum()
    print(f"categories: {len(categories)} whole-degree bins from train, "
          f"{categories[0]}..{categories[-1]}F "
          f"(val rows with a true value train never saw: {val_outside})")

    t0 = time.time()
    fitted = ordinal.fit(train, predictors, target_col, categories, mcfg, **fit_kwargs)
    retvals = fitted.result.mle_retvals
    gopt = retvals.get("gopt")
    gnorm = float(np.max(np.abs(gopt))) if gopt is not None else None
    print(f"fit: {time.time() - t0:.1f}s, converged={retvals.get('converged')}, "
          f"warnflag={retvals.get('warnflag')}, iterations={retvals.get('iterations')}, "
          f"max|grad|={gnorm}")

    baseline_col = f"fcst_{target}_txn_f"
    splits_to_report = [("train", train), ("val", val)]
    if eval_test:
        splits_to_report.append(("test", complete[complete["split"] == "test"]))
    for split_name, split_frame in splits_to_report:
        expected = ordinal.predict_expected(fitted, split_frame)
        mode = ordinal.predict_mode(fitted, split_frame)
        ev = evaluate.evaluate(split_frame, target_col, expected, mode, categories, baseline_col)
        print(evaluate.report(target, split_name, ev))


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--config", default=None, help="path to config.yaml")
    parser.add_argument("--target", choices=TARGETS, default=None,
                         help="fit one model only (default: both)")
    parser.add_argument("--method", default="lbfgs", help="scipy optimizer for OrderedModel.fit")
    parser.add_argument("--maxiter", type=int, default=8000)
    parser.add_argument("--eval-test", action="store_true",
                         help="ALSO evaluate on the test split -- increment 4, one time only. "
                              "Off by default so ordinary runs never touch test.")
    args = parser.parse_args()

    if args.eval_test:
        print("*** --eval-test set: the held-out TEST split will be scored this run ***")

    load = (lambda fn: fn(args.config) if args.config else fn())
    cfg = load(load_config)
    mcfg = load(load_model_config)

    path = cfg.processed_dir / f"{cfg.station.id}_features_hourly.parquet"
    frame = pd.read_parquet(path)
    print(f"loaded {len(frame):,} rows x {frame.shape[1]} cols from {path}")
    table_columns = frame.columns.tolist()

    frame["split"] = splits.assign(frame["local_day"], mcfg)
    print("split (days): " + ", ".join(
        f"{name}={frame.loc[frame['split'] == name, 'local_day'].nunique()}"
        for name in ("train", "val", "test")))

    fit_kwargs = {"method": args.method, "maxiter": args.maxiter, "disp": True}
    targets = [args.target] if args.target else list(TARGETS)
    for target in targets:
        run_one(frame, target, table_columns, mcfg, fit_kwargs, eval_test=args.eval_test)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
