"""Basic evaluation for one target's fitted model: MAE and a standard ordinal
metric (quadratic weighted kappa), reported against the NBM single-feature
baseline on the SAME split -- not stage 4b's reference figure, which was
measured over a different population.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd


@dataclass
class SplitEval:
    n: int
    mae_expected: float
    mae_mode: float
    qwk_expected: float
    qwk_mode: float
    baseline_mae: float


def _nearest_index(idx: dict, cats: np.ndarray, v) -> int:
    """Nearest category's index. `v` (true or predicted) may fall outside the
    model's category set -- e.g. a val-split true value train never observed
    (see ordinal.category_range). QWK still needs SOME cell for it; snapping
    to the nearest modeled category is the closest analogue to how MAE
    already treats it (the raw degree distance, not a hard membership test)."""
    if v in idx:
        return idx[v]
    return idx[min(cats, key=lambda c: abs(c - v))]


def _qwk(y_true: np.ndarray, y_pred: np.ndarray, categories: list[int]) -> float:
    """Quadratic weighted kappa over the fixed category set."""
    cats = np.array(categories)
    n_cat = len(cats)
    idx = {c: i for i, c in enumerate(cats)}
    t = np.array([_nearest_index(idx, cats, v) for v in y_true])
    p = np.array([_nearest_index(idx, cats, int(round(v))) for v in y_pred])

    O = np.zeros((n_cat, n_cat))
    for a, b in zip(t, p):
        O[a, b] += 1
    W = (np.subtract.outer(np.arange(n_cat), np.arange(n_cat)) ** 2).astype(float)
    hist_t = O.sum(axis=1)
    hist_p = O.sum(axis=0)
    E = np.outer(hist_t, hist_p) / O.sum()
    num = (W * O).sum()
    den = (W * E).sum()
    return 1 - num / den if den > 0 else float("nan")


def evaluate(frame: pd.DataFrame, target: str, expected: np.ndarray, mode: np.ndarray,
             categories: list[int], baseline_column: str) -> SplitEval:
    y_true = frame[target].astype(int).to_numpy()
    baseline = frame[baseline_column].to_numpy()

    return SplitEval(
        n=len(frame),
        mae_expected=float(np.mean(np.abs(expected - y_true))),
        mae_mode=float(np.mean(np.abs(mode - y_true))),
        qwk_expected=_qwk(y_true, expected, categories),
        qwk_mode=_qwk(y_true, mode, categories),
        baseline_mae=float(np.mean(np.abs(baseline - y_true))),
    )


def report(name: str, split_name: str, ev: SplitEval) -> str:
    return (
        f"[{name}] {split_name} (n={ev.n}): "
        f"MAE expected={ev.mae_expected:.3f}F mode={ev.mae_mode:.3f}F "
        f"| QWK expected={ev.qwk_expected:.3f} mode={ev.qwk_mode:.3f} "
        f"| baseline (raw txn) MAE={ev.baseline_mae:.3f}F"
    )
