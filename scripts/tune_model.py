#!/usr/bin/env python
"""Stage 5, increment 3: one sweep cell -- fit ONE (target, spline_df, alpha)
combination and report train/val MAE + QWK. Test set is never touched.

    python scripts/tune_model.py --target today --spline-df 3 --alpha 0

Meant to be invoked many times (one process per grid cell) so cells can run
in parallel rather than one script looping serially. Does not write
config.yaml -- selecting a final setting is a gated decision (CLAUDE.md rule
11), done by hand after the sweep results are reviewed.

SWEEP CELLS USE maxiter=2000, NOT full convergence. Increment 2 showed
maxiter=2000 (unconverged, warnflag=1) already matches the fully-converged
MAE almost exactly at spline_df=5/alpha=0 (val MAE 1.701 vs 1.701F, 2.048 vs
2.045F) -- so it stands in as a cheap ranking proxy across the grid. This is
NOT re-verified at every (df, alpha) cell; the cell actually selected gets a
full-convergence refit (train_model.py, maxiter raised as needed) before
being locked in, same as increment 2's process.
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


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default=None)
    parser.add_argument("--target", choices=("today", "tomorrow"), required=True)
    parser.add_argument("--spline-df", type=int, required=True)
    parser.add_argument("--alpha", type=float, required=True)
    parser.add_argument("--maxiter", type=int, default=2000)
    parser.add_argument("--method", default="lbfgs")
    args = parser.parse_args()

    load = (lambda fn: fn(args.config) if args.config else fn())
    cfg = load(load_config)
    mcfg = load(load_model_config)

    frame = pd.read_parquet(cfg.processed_dir / f"{cfg.station.id}_features_hourly.parquet")
    table_columns = frame.columns.tolist()
    frame["split"] = splits.assign(frame["local_day"], mcfg)

    target_col = f"tmax_f_{args.target}"
    predictors = features.predictors_for(args.target, table_columns)
    complete, _ = missing.complete_cases(frame, target_col, predictors)
    train = complete[complete["split"] == "train"]
    val = complete[complete["split"] == "val"]
    categories = ordinal.category_range(train[target_col])

    fit_kwargs = {"method": args.method, "maxiter": args.maxiter, "disp": False}
    t0 = time.time()
    fitted = ordinal.fit(train, predictors, target_col, categories, mcfg,
                          spline_df=args.spline_df, alpha=args.alpha, **fit_kwargs)
    elapsed = time.time() - t0
    retvals = fitted.result.mle_retvals
    gopt = retvals.get("gopt")
    gnorm = float(np.max(np.abs(gopt))) if gopt is not None else None

    baseline_col = f"fcst_{args.target}_txn_f"
    results = {}
    for split_name, split_frame in (("train", train), ("val", val)):
        expected = ordinal.predict_expected(fitted, split_frame)
        mode = ordinal.predict_mode(fitted, split_frame)
        results[split_name] = evaluate.evaluate(split_frame, target_col, expected, mode,
                                                  categories, baseline_col)

    tr, va = results["train"], results["val"]
    print(f"CELL target={args.target} spline_df={args.spline_df} alpha={args.alpha} "
          f"fit_s={elapsed:.0f} converged={retvals.get('converged')} "
          f"warnflag={retvals.get('warnflag')} maxgrad={gnorm} "
          f"train_mae={tr.mae_expected:.4f} train_qwk={tr.qwk_expected:.4f} "
          f"val_mae={va.mae_expected:.4f} val_qwk={va.qwk_expected:.4f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
