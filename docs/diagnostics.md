# Stage 6 — Model diagnostics

Two inspection views over the two locked stage-5 models, **train and val only**.
No model, config, split, predictor or tuning change; `config.yaml` is untouched.
Descriptive record — see [STATE.md](STATE.md#what-stage-6-produced) for the
session summary. Numbers are copied from there, not recomputed.

## Run it

```bash
python scripts/inspect_views.py --list                              # what exists
python scripts/inspect_views.py --views model_pit model_residual_vs_level
python scripts/inspect_views.py --views model_pit --refresh         # ignore cache, refit
```

Views write PNGs to the gitignored `inspect_out/`. `--refresh` makes stage 6
views ignore the render cache and refit the models. A cold fit costs about
13 min (today) + 28 min (tomorrow).

## What produces the data

`src/wx/model/diagnostics.py` refits each locked model with the same split,
predictors, complete-case rule, train-only categories and `maxiter=8000` as
`train_model.py`, then returns per-row: expected value, mode, NBM baseline, and
the predicted CDF at the label (`P(Y ≤ y−1)`, `P(Y ≤ y)`).

**Test is never scored.** Test rows are filtered out before any `predict_proba`;
both predicted frames hold 0 test rows and end at 2025-07-29 (`val_end`).

Rows scored (complete-case): today train 11,311 / val 2,621; tomorrow train
12,376 / val 2,886.

## The render cache

`src/wx/model/diagnostics_cache.py` stores the predicted frames at
`inspect_out/model_predictions_<target>_<key>.parquet`. It is a **render cache
only** — never a model input, gitignored.

The key hashes: the `model:` config block, the predictor list, the git SHA, the
bytes of `src/wx/model/*.py` (a dirty tree shares its SHA with a clean one), the
feature table's size and mtime, and the fit kwargs. A miss refits and deletes
that target's stale files; `--refresh` forces a refit.

Known residual risk: a change to a module outside `src/wx/model/` that the fit
depends on does not invalidate the cache. A cache miss after a source edit was
not exercised.

## View 1 — `model_pit`

PIT calibration histogram, faceted model (today, tomorrow) × split (train, val).

- Non-randomized **mean-CDF PIT** (Czado et al.), 10 bins, no sampling band —
  rows are autocorrelated within a day, so only gross shape is interpretable.
- Considered and not used: randomized PIT (seed-dependent picture); mid-PIT
  (humped even when calibrated).

## View 2 — `model_residual_vs_level`

Signed residual (expected − label) against the model's predicted level, same
facets.

- 5 °F buckets of the **model's** predicted level; buckets under 20 rows are
  suppressed.
- The NBM baseline (`txn − label`) is grouped by the **same model level on the
  same rows**. It is NBM error on the rows the model placed in each bucket, not
  NBM error at that temperature.

## Observation

Both models look well-calibrated on train and run warm on val (Mar–Jul 2025):

- Train PIT is flat. Val PIT is skewed toward low values — first bin ≈1.8
  (today), ≈1.4 (tomorrow) against a flat 1.0 — meaning the label lands in the
  lower tail of the predicted distribution.
- Val residuals are positive in most buckets, which agrees.

This is a reading of the plots. **The cause was not tested**: seasonal shift
versus overfit is undetermined. Nothing here implies a bias correction or any
model change, and it bears on none of the open decisions (a), (b), (c).

**Thin-tail caveat:** the extreme val buckets hold as few as ~21 rows (today
val). Read direction, not magnitude; read the tails from the train facets.

## Verified behaviors

- A second render hits the cache (~2 s). `--refresh` refits and reproduces both
  plots and both predicted frames byte-identically.
- Every fit emits `HessianInversionWarning`; both fits converge (`warnflag=0`,
  otherwise it raises). Its cause is uninvestigated, carried in from stage 5.

## Layout

| Path | Role |
|---|---|
| `src/wx/model/diagnostics.py` | refit + per-row predictive summaries (train, val) |
| `src/wx/model/diagnostics_cache.py` | self-invalidating render cache |
| `scripts/inspect_views.py` | `model_pit`, `model_residual_vs_level` views |
