# Project state — start here

Written at the close of **session 1 (data extraction)**, 2026-08-04, so the next
session can start cold. If you read one thing first, read
[the hard downstream rule](#the-hard-downstream-rule).

Stage 1 is **complete**. No modeling, no features, no trading logic, and no
real-time path exists yet — by design, not omission.

---

## The hard downstream rule

> **Labels anchor to the official CLI daily max — NOT the max of this series.**

`NYC_30min.parquet` is a **feature source**. Its `tmpf_max` column is an input,
never a target. The daily-high label must come from the official Climatological
Report (CLI) daily max for the station.

This is not a preference. It is what makes the rest of the design safe — most
directly, it is why the loose spike filter is acceptable (a stray high bin adds
feature noise but cannot corrupt a label that does not come from this file). If
someone later derives labels from `tmpf_max`, that reasoning silently breaks and
the model trains against its own noise. Do not do it.

---

## What stage 1 produced

`data/processed/NYC_30min.parquet` — Central Park (KNYC), 30-minute series.

| | |
|---|---|
| Rows (30-min bins) | **52,534** |
| Bins with a temperature | **38,817 (73.9%)** |
| Coverage | requested **2023-01-01 → 2025-12-31**; last populated bin **2025-12-30 15:30 UTC** |
| Raw cache | `data/raw/NYC/1min/YYYY-MM.parquet`, 36 monthly files, ~12 MB |
| Sample-week chart | `data/processed/NYC_sample_week.png` |

Schema, keyed by `timestamp_utc`:

| Column | Type | Meaning |
|---|---|---|
| `timestamp_utc` | datetime64[us, UTC] | Bin start. Left-labelled, left-closed: `14:00Z` covers `[14:00, 14:30)` |
| `tmpf_mean` | float64 | Mean temperature in the bin, °F |
| `tmpf_max` | float64 | Max single minute in the bin, °F — a **feature**, not a label |
| `n_obs` | int64 | Valid 1-minute temperatures in the bin, 0–30 |
| `dwpf_mean` | float64 | Mean dewpoint, °F |
| `sknt_mean` | float64 | Mean wind speed, knots |
| `pres1_mean` | float64 | Mean station pressure, inHg |

Conventions that matter downstream:

- **All timestamps are UTC.** The station's local tz (`America/New_York`) is in
  config and used for no math yet. It exists because "daily high" is a
  local-calendar-day concept — including DST-shifted days.
- **Bins are left-closed**, so a row carries no information from after its own
  timestamp. The series is causal as written; keep it that way when building
  features.
- **Bins with `n_obs < 5` are nulled** but retain `n_obs`, so thin bins are
  visible rather than looking confident.
- **QC nulls, never interpolates.** There are no fabricated values in this file.

Full detail: [data_extraction.md](data_extraction.md).

## Verified behaviors

Checked by running them this session, not assumed:

- **Idempotency** — a second run reports `fetched=0 refreshed=0 cached=36
  failed=0` and re-hits the network zero times. An interrupted backfill resumes.
- **Monthly chunking** — the range is split on calendar-month boundaries, so
  widening it later reuses every cached month instead of straddling them.
- **Retry with backoff** — exponential + jitter on timeouts and 429/5xx;
  non-retryable responses raise immediately instead of hammering the service.
  Requests are throttled to one per 2s.
- **Lag re-fetch** — the archive trails real time by 18–36h (measured: newest
  row ~30h old). A month ending inside `date_range.lag_days` is re-fetched every
  run rather than trusted as complete.
- **Station id is an explicit per-station value** — `id: KNYC` +
  `network_id: NYC` in config, with no derivation rule. A missing `network_id`
  is a load-time error. Do not reintroduce a "strip leading K" shortcut when
  adding stations; look each id up.
- **Output integrity** — index monotonic and unique; `tmpf_max >= tmpf_mean` on
  all 38,817 populated rows.

## The coverage finding

**73.9% of bins carry a temperature. This is a property of the upstream IEM
archive, not of this pipeline**, and it was left as-is.

- **2023-11 is entirely absent** — the 1-minute endpoint returns a bare header.
  The hourly METAR service *does* have those days, so the station was
  reporting; the 1-minute archive simply lacks it.
- **2023 is the worst year at 60.1%** coverage, vs 82.3% (2024) and 79.3%
  (2025). 2023-06 returns rows whose temperature field is null (11,466 valid of
  32,870 rows).
- 439 gaps; median 7h, 87 longer than 12h, longest ~51 days.
- **Missingness is uniform across the UTC hour** (72–76% in every hour). The
  gaps are not concentrated in the afternoon, so they **cost sample size but do
  not bias the daily peak**. This is the key fact for decision (a) below.

Nothing was filled, interpolated, or substituted to raise this number, and
nothing should be.

## Open decisions — UNRESOLVED, for the modeling session

These are **not** recommendations awaiting implementation. They are genuinely
open, they depend on modeling choices not yet made, and each trades something
real. Do not resolve them silently in passing.

### (a) Keep 2023 with low-coverage-day flags, vs narrow to 2024–2025

- Keeping 2023 preserves a third year of seasonal variation at 60.1% coverage.
- Narrowing to 2024–2025 gives ~80% coverage and costs a full year of samples.
- **Evidence to weigh:** missingness in 2023 is uniform across the UTC hour, so
  its gaps cost sample size but do not bias the peak. That bears on the cost of
  keeping 2023 — it does not settle it. It has to be weighed against how
  sensitive the chosen model is to sample count vs per-day completeness, which
  is not known until a model exists.
- If 2023 is kept, the mechanism (per-day coverage flag as a feature, sample
  weighting, or neither) is part of this decision, not a given.
- Evaluate this against the model actually chosen. Do not treat the uniformity
  fact alone as sufficient to land either way.

### (b) Whether to backfill 2023-11 from NCEI ISD

- The month is wholly missing from the IEM 1-minute archive.
- If backfilled, the source should be **NCEI ISD**, not the coarser METAR
  service — ISD is the higher-resolution archive and the appropriate comparison.
- Open questions: does ISD actually have sub-hourly KNYC data for 2023-11, and
  is mixing a second provider's records into one series acceptable at all?
  Mixing resolutions or providers is a design decision with its own biases, not
  a cleanup step.

### (c) Minimum per-day coverage threshold for a valid label-day

- A day with only a handful of populated bins should probably not count as a
  training day, but no threshold has been chosen.
- Interacts with (a): the threshold largely determines how much of 2023
  survives, so decide (c) before concluding (a).
- Note this is about **feature-side** coverage. The label itself comes from CLI
  (see the hard rule), so a day can have a valid label with poor intraday
  coverage — which is exactly why a threshold is needed.

## Scope boundary

Session 1 was data extraction only, and stayed there. Not built, deliberately:
features, model, backtest, trading logic, live/real-time feed. The IEM 1-minute
archive lags 18–36h and is a **training source only** — it cannot serve a
real-time path, so do not wire one to it.

## Rebuilding

```bash
python scripts/build_dataset.py              # fill cache gaps, rebuild, validate
python scripts/build_dataset.py --no-fetch   # rebuild from cache, no network
python scripts/build_dataset.py --force      # re-download every month
```

Uses the `machine_learning` conda env (pandas 3.0.2, requests, pyarrow, PyYAML,
matplotlib).

**The raw layer under `data/raw/` is immutable.** QC and resampling parameters
can be changed in [config.yaml](../config.yaml) and replayed with `--no-fetch`
at no cost to the service and no loss of history. Never edit files in
`data/raw/` in place.
