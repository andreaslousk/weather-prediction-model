# weather-prediction-model

Intraday daily-high-temperature model for Central Park (KNYC).

**Current state:** stages 1–6 are complete and merged: data extraction
(stages 1–3), the stage 4 causal feature table with its stage 4b validation
suite, stage 5's two ordinal logistic models (today, tomorrow), and stage 6's
model-diagnostic views. No backtest, trading logic, or live feed exists — by
design.

## Pipeline

```bash
python scripts/build_dataset.py     # stage 1: 30-min observed series (IEM 1-minute ASOS)
python scripts/build_forecasts.py   # stage 2: archived as-issued NBM forecasts
python scripts/build_labels.py      # stage 3: official CLI daily-max labels
python scripts/build_features.py    # stage 4: one causal hourly feature table, two targets
pytest                              # stage 4b: feature-table validation suite
python scripts/train_model.py       # stage 5: fit both ordinal models (train/val reported)
python scripts/tune_model.py --target today --spline-df 5 --alpha 0   # stage 5: one sweep cell
python scripts/inspect_views.py     # stage 6 (and earlier): render inspection views to inspect_out/
```

`build_dataset.py`, `build_forecasts.py` and `build_labels.py` take `--no-fetch`
(rebuild from cache, no network) and `--force`. `build_features.py` fetches
nothing by construction and takes `--no-coverage-cut` instead. Full flag
runbook: [docs/STATE.md](docs/STATE.md#rebuilding). Everything runs in the
`machine_learning` conda env.

## Docs — read [docs/STATE.md](docs/STATE.md) first

| Doc | What it covers |
|---|---|
| [docs/STATE.md](docs/STATE.md) | **Start here.** What exists, verified behaviors, the open decisions, the hard label rule |
| [CLAUDE.md](CLAUDE.md) | Standing rules for working in this repo |
| [docs/data_extraction.md](docs/data_extraction.md) | Stage 1 — endpoint, schema, QC, coverage |
| [docs/forecast_extraction.md](docs/forecast_extraction.md) | Stage 2 — NBM archive, day boundary, bias finding |
| [docs/label_extraction.md](docs/label_extraction.md) | Stage 3 — CLI vs GHCN, revisions, day-boundary confirmation |
| [docs/feature_engineering.md](docs/feature_engineering.md) | Stage 4 — the feature table, causality boundary, decision (c) |
| [docs/modeling.md](docs/modeling.md) | Stage 5 — the two ordinal models, split, tuning, evaluation |
| [docs/diagnostics.md](docs/diagnostics.md) | Stage 6 — PIT and residual views, render cache, the val observation |
