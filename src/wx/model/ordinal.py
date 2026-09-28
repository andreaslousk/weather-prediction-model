"""Fit an ordinal-logistic-with-smoothing-splines model for one target.

Stack confirmed session 7 (CLAUDE.md rule 11 gate): `statsmodels.OrderedModel`
+ a `patsy` natural cubic spline basis (`cr`) per predictor -- both already
installed, no new dependency. This is a regression-spline basis with a fixed
degrees of freedom (`model.spline_df`), not a penalized smoother with an
automatic smoothness parameter; that is the trade-off accepted at the gate
against the alternative (R's `mgcv` via `rpy2`).

`OrderedModel` wants no constant column. With many spline terms across many
predictors, patsy's own "-1" is not enough -- statsmodels' internal
constant-detection (`has_constant`) can find the ones vector reconstructible
from a combination of that many columns, so the check is disabled explicitly
(`hasconst=False`) rather than worked around by dropping columns.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

import numpy as np
import pandas as pd
from patsy import dmatrix, build_design_matrices
from patsy.design_info import DesignInfo
from statsmodels.miscmodels.ordinal_model import OrderedModel
from statsmodels.miscmodels.ordinal_model import OrderedResultsWrapper

from .config import ModelConfig


@dataclass
class FittedOrdinal:
    result: OrderedResultsWrapper
    design_info: DesignInfo
    categories: list[int]
    predictors: list[str]


class RidgeOrderedModel(OrderedModel):
    """OrderedModel with an optional L2 penalty on the spline coefficients.

    Not applied by increment 1/2 (`OrderedModel` has no `fit_regularized`
    method -- confirmed by inspection, plain unpenalized MLE). `alpha=0.0`
    reproduces that exact behaviour.

    Only overrides `loglikeobs`: `OrderedModel.loglike` is inherited as
    `self.loglikeobs(params).sum()`, and `GenericLikelihoodModel.score` takes
    a numerical gradient of `self.loglike` (`approx_fprime`) -- no analytic
    score/hessian is overridden elsewhere in the class, so a change here
    alone is enough to keep the optimizer's gradient consistent with the
    penalized objective.

    The penalty applies to the first `k_vars` params (the spline design
    matrix's coefficients) only, never the trailing `k_levels - 1` ordinal
    threshold parameters -- those are cutpoints, not regression coefficients,
    and shrinking them toward zero has no natural interpretation.
    """

    def __init__(self, *args, alpha: float = 0.0, **kwargs):
        self.alpha = alpha
        super().__init__(*args, **kwargs)

    def loglikeobs(self, params):
        ll = super().loglikeobs(params)
        if self.alpha:
            beta = params[:self.k_vars]
            ll = ll - 0.5 * self.alpha * np.sum(beta ** 2) / self.nobs
        return ll


def spline_formula(predictors: Sequence[str], spline_df: int) -> str:
    terms = " + ".join(f"cr({c}, df={spline_df})" for c in predictors)
    return terms + " - 1"


def category_range(labels: pd.Series | Sequence[pd.Series]) -> list[int]:
    """Every whole-degree value observed in `labels`.

    Must be called on TRAIN alone, not the full table: statsmodels'
    OrderedModel declares `k_levels` from a Categorical dtype's full category
    list, but its likelihood/`start_params` code separately infers the
    threshold count from `np.unique` of what is actually PRESENT -- a
    category declared but absent from training data desyncs the two and
    crashes at fit time (200+73 params built vs. 200+76 expected, observed
    directly). A category in val/test that train never saw is not itself a
    problem: the expected-value point prediction and MAE against it are still
    well-defined, it is simply outside what the model was trained to
    distinguish -- a real, reportable limitation, not a bug to route around.
    """
    if isinstance(labels, pd.Series):
        labels = [labels]
    values = pd.concat(labels).dropna().astype(int)
    return sorted(values.unique().tolist())


def fit(train: pd.DataFrame, predictors: Sequence[str], target: str,
        categories: Sequence[int], mcfg: ModelConfig, spline_df: int | None = None,
        alpha: float = 0.0, **fit_kwargs) -> FittedOrdinal:
    """`spline_df` overrides `mcfg.spline_df` when given (for sweeping without
    mutating config.yaml's confirmed default). `alpha=0.0` is unpenalized MLE,
    identical to increments 1-2."""
    df = spline_df if spline_df is not None else mcfg.spline_df
    formula = spline_formula(predictors, df)
    exog = dmatrix(formula, train[list(predictors)], return_type="dataframe")
    # Must be a Series wrapping the Categorical, not a bare Categorical --
    # OrderedModel only takes the `is_pandas` branch (which preserves the
    # FULL declared category set, including categories absent from train) for
    # a pd.Series. A bare Categorical silently falls through to
    # np.unique(endog), which infers categories from what's actually present
    # and drops the rest -- desyncing train's category set from val/test's.
    endog = pd.Series(
        pd.Categorical(train[target].astype(int), categories=list(categories), ordered=True),
        index=train.index)

    model = RidgeOrderedModel(endog, exog, distr=mcfg.distr, hasconst=False, alpha=alpha)
    result = model.fit(**fit_kwargs)
    return FittedOrdinal(result=result, design_info=exog.design_info,
                          categories=list(categories), predictors=list(predictors))


def predict_proba(fitted: FittedOrdinal, frame: pd.DataFrame) -> np.ndarray:
    """Predicted category probabilities on new data, using TRAIN's spline knots.

    `build_design_matrices` replays the fitted design (same `cr()` knot
    placement) rather than re-fitting a fresh spline basis on `frame` --
    refitting independently would silently place different knots for
    val/test than train.
    """
    exog = build_design_matrices([fitted.design_info], frame[fitted.predictors])[0]
    return fitted.result.model.predict(fitted.result.params, exog=np.asarray(exog))


def predict_expected(fitted: FittedOrdinal, frame: pd.DataFrame) -> np.ndarray:
    """Point prediction: probability-weighted mean over ordinal categories."""
    proba = predict_proba(fitted, frame)
    cats = np.array(fitted.categories)
    return proba @ cats


def predict_mode(fitted: FittedOrdinal, frame: pd.DataFrame) -> np.ndarray:
    """Point prediction: the single most probable category."""
    proba = predict_proba(fitted, frame)
    cats = np.array(fitted.categories)
    return cats[np.argmax(proba, axis=1)]
