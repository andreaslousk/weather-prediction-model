# weather-prediction-model

Intraday daily-high-temperature model for Central Park (KNYC).

**Current state:** data extraction (stages 1–3) and the stage 4 causal feature
table are complete and merged. Stage 4b adds a standing test suite validating
that table. No model, backtest, or live feed exists yet — by design.

## Pipeline

```bash
python scripts/build_dataset.py     # stage 1: 30-min observed series (IEM 1-minute ASOS)
python scripts/build_forecasts.py   # stage 2: archived as-issued NBM forecasts
python scripts/build_labels.py      # stage 3: official CLI daily-max labels
python scripts/build_features.py    # stage 4: one causal hourly feature table, two targets
pytest                              # stage 4b: feature-table validation suite
```

Each `build_*` script takes `--no-fetch` (rebuild from cache, no network) and
`--force`. Everything runs in the `machine_learning` conda env.

## Docs — read [docs/STATE.md](docs/STATE.md) first

| Doc | What it covers |
|---|---|
| [docs/STATE.md](docs/STATE.md) | **Start here.** What exists, verified behaviors, the open decisions, the hard label rule |
| [CLAUDE.md](CLAUDE.md) | Standing rules for working in this repo |
| [docs/data_extraction.md](docs/data_extraction.md) | Stage 1 — endpoint, schema, QC, coverage |
| [docs/forecast_extraction.md](docs/forecast_extraction.md) | Stage 2 — NBM archive, day boundary, bias finding |
| [docs/label_extraction.md](docs/label_extraction.md) | Stage 3 — CLI vs GHCN, revisions, day-boundary confirmation |
| [docs/feature_engineering.md](docs/feature_engineering.md) | Stage 4 — the feature table, causality boundary, decision (c) |
