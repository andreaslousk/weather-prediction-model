# weather-prediction-model

Intraday daily-high-temperature model for Central Park (KNYC).

**Current stage: data extraction and feature engineering** — no model, backtest,
trading logic, or live feed.

- [docs/STATE.md](docs/STATE.md) — **start here**: what exists, verified
  behaviors, open decisions, and the downstream label rule.
- [docs/data_extraction.md](docs/data_extraction.md) — endpoint, schema,
  assumptions, coverage report.

```bash
python scripts/build_dataset.py
```
