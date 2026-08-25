# Stage 4 — Feature engineering

Builds two causal feature tables over stages 1–3's outputs. Nothing is fetched:
this stage is derived-layer only and replays the processed tables, so it is
`--no-fetch` by construction and costs the upstream services nothing.

> **STATUS: the code is complete, the stage is NOT closed.** Open decisions
> (a), (b) and (c) are still **UNRESOLVED** (CLAUDE.md rules 11 and 12). The
> tables are built with **no coverage cut applied** and every row carries its
> coverage measured instead. The proposals and the evidence behind them are in
> [Gate (c)](#gate-c--minimum-per-row-coverage--proposed-awaiting-confirmation)
> below; (a) and (b) are deliberately untouched because they sit downstream
> of (c).

## Run it

```bash
python scripts/build_features.py                  # both tables
python scripts/build_features.py --model day_of   # one of them
```

## The two models — stated before any gate was evaluated

Both predict **the same quantity**: local-standard day D's official CLI daily
maximum, `tmax_f` from `KNYC_labels.parquet`. CLAUDE.md rule 1 — never
`tmpf_max`, never a forecast `txn`, never a running max. The running observed
max is a **feature** in both tables and is never a target and never a
truncation bound.

They differ only in what each row is allowed to see.

| | day-before | day-of |
|---|---|---|
| Predicts | day D's official high | day D's official high, with part of D already observed |
| Runs during | local-standard day **D−1** | local-standard day **D** |
| Update trigger | **event-driven** — a stage-1 bin closes, or an NBM run is issued | **hourly clock** from local-standard midnight of D |
| Cutoff window | `[00:00 LST D−1, 00:00 LST D)` | hours 0–23 LST of D |
| Rows | 43,121 | 26,255 |
| Rows per target day | ~39 (thins with the data) | 24 |

**The day-before model is not on a clock.** A row exists at each instant new
information actually arrived. Where the archive has a gap no observation event
fires and no row exists — the cadence thins with the data rather than
manufacturing rows over absent observations (CLAUDE.md rule 7). This has a
useful side effect: low-coverage days generate fewer rows on their own, before
any threshold is considered. Mean per-row coverage is 86.0% in the day-before
table against 73.9% in the fixed-clock day-of table.

**There is deliberately no synthetic terminal row at midnight.** The day-of
table's hour-0 row *is* the handoff: it sees exactly what the day-before
model's last row saw, and is verified to know nothing of its own day
(`day_bins_so_far == 0` on all 1,093 such rows, `day_tmpf_max_so_far` null on
all of them).

## The causality boundary

CLAUDE.md rule 4. One implementation, in
[src/wx/features/availability.py](../src/wx/features/availability.py), so the
rule has one place to audit rather than one per feature function.

**Observations — a bin is not readable until it has closed.** Stage 1's bins
are left-labelled and left-closed: the bin stamped 14:00 covers
`[14:00, 14:30)`, so it is not knowable until 14:30. A row whose cutoff is
14:00 may read bins stamped up to **13:30**. That is
`features.observation_lag_bins`, which config load refuses to let drop below 1
— a lag of 0 leaks half an hour of the future into every row and still
produces a table that looks entirely plausible.

**Forecasts — the test is on `issue_time`, never `target_time`.** A forecast's
target is by construction in the future of its issue (rule 6 asserts lead > 0),
which is exactly why filtering on the wrong one hands the model the answer.

**Archive lag is deliberately not modelled.** Stage 1's archive trails real
time by 18–36h and the MOS archive by ~5h, but those are properties of *these
training sources*, not of the information: an observation exists once its bin
closes and a forecast exists once its cycle is issued. CLAUDE.md rule 10 —
every archive here is a training source and no real-time path exists, so there
is no live feed whose latency these cutoffs would have to match.

### Verified, this session

Asserted mechanically on every build (`assert_no_leakage`, `assert_label_is_cli`)
and additionally checked by hand:

- **Hand check**, day-of row for 2024-07-18 at 2:00 PM local standard: 28 bins
  of that day are visible, their hand-computed max is 86.0 °F, the table says
  86.0 °F. The first hidden bin (85.0 °F) is not incorporated. Trailing-3h max
  matches by hand.
- **Handoff**: all 1,093 hour-0 rows carry `day_bins_so_far == 0` and a null
  running max.
- **Monotone information**: the day-of running max decreases within a day on
  **0 of 1,094 days**.
- **Window**: every day-before cutoff lands in `[0, 23:30]` into D−1, and
  `target_local_day − run_local_day == 1` on every row.
- **Label provenance**: `tmax_f` equals the CLI label for the target day on
  100% of rows in both tables. It coincidentally equals `day_tmpf_max_so_far`
  on 2,032/43,121 and 6,081/26,255 rows — a coincidence, not a derivation, and
  `assert_label_is_cli` fails the build if the columns are ever *identical*.

## The forecast side — one product, and a structural finding

`features.forecast_model: NBS`, alone. CLAUDE.md rule 8: NBE begins at lead
17h, so on any day-of cutoff after mid-morning it has no forecast for that day
at all — a structurally absent column, indistinguishable from a missing value
once both are null. NBE remains an **anticipated widening** for a
longer-horizon model, not a rejection. `assert_lead_band` confirms on every
build that the observed lead range sits inside the chosen product's published
band, so no row is reaching for a forecast the product never made.

> **Structural finding, verified this session: NBS's `txn` daily maximum for
> day D bottoms out at lead 17h.** The `txn` leads available for a target day
> are exactly 17, 23, 29 … 71h, so the last run carrying a daily-max forecast
> for day D is **07Z on D — 2:00 AM local standard time**. For every day-of
> cutoff after that the daily-max forecast is **frozen**, and by late evening
> it is 21h stale (median age at cutoff: 10.0h, max 27.0h).

That would leave the day-of model with no forecast input that updates during
the day. The fix uses the same product and the same already-derived stage 2
columns — no new source, no union: **`fcst_tmp_rest_max_f`, the maximum
forecast `tmp` over the part of day D still ahead of the cutoff**, from the
freshest run available at that cutoff. The hourly `tmp` fields run 3-hourly
from lead 5h and refresh on all four cycles, so this feature's median run age
is 4.0h against `txn`'s 10.0h.

It is a **different quantity** from `txn` — a max of 3-hourly point forecasts
under-samples a true daily max — so it is carried *alongside* `txn`, not
instead of it. It is present on 91.7% of day-of rows; the absent 8.3% are
cutoffs after roughly 9 PM local standard, where no forecast hour of day D is
still ahead. That absence is structural and determinate, and
`fcst_rest_first_target` is null on exactly those rows, so a reader can tell it
apart from missing data.

## Output schema

`data/processed/KNYC_features_day_before.parquet` (43,121 × 50) and
`KNYC_features_day_of.parquet` (26,255 × 51). Both carry the same feature
columns; only `cutoff_hour_lst` is extra on the day-of table, and it describes
the cutoff rather than the data.

| Group | Columns |
|---|---|
| Key | `target_local_day`, `cutoff`, `run_local_day`, `trigger`, (`cutoff_hour_lst`) |
| Observation, latest | `obs_tmpf_f`, `obs_dwpf_f`, `obs_sknt_kt`, `obs_pres1_inhg`, `obs_bin`, `obs_age_h`, `obs_visible_through` |
| Observation, trailing | `obs_tmpf_max_{1,3,6,12,24}h`, `obs_tmpf_mean_{…}h`, `obs_tmpf_trend_{…}h` |
| Observation, day-relative | `day_tmpf_max_so_far`, `day_tmpf_min_so_far`, `day_bins_so_far`, `prev_day_tmpf_max`, `prev_day_bins` |
| Coverage | `obs_bins_24h`, `obs_coverage_24h` |
| Forecast, daily max | `fcst_txn_f`, `fcst_xnd_f`, `fcst_tmp_f`, `fcst_tsd_f`, `fcst_dpt_f`, `fcst_dsd_f`, `fcst_issue_time`, `fcst_target_time`, `fcst_lead_h`, `fcst_age_h` |
| Forecast, rest of day | `fcst_tmp_rest_max_f`, `fcst_tsd_rest_max_f`, `fcst_rest_issue_time`, `fcst_rest_first_target`, `fcst_rest_age_h` |
| **Label** | **`tmax_f`** (official CLI daily max), `label_product` |

`obs_tmpf_trend_{N}h` is the current bin's departure from its own trailing
N-hour mean, **not** a point-to-point difference against the bin N hours back.
The point form was built first and measured: because it needs one specific past
bin to exist, its null rate tracked the *shape* of a gap rather than how much
data was missing — 60% null in the 65–75% coverage band against 24% in the
better-covered 75–90% band. The rolling form degrades smoothly (4.4% vs 21.7%
in the same bands).

### Rows dropped, and why (rule 8 — intersection, not union)

A row survives only where all three sources have something for it. Counts print
on every build:

| | day-before | day-of |
|---|---|---|
| Rows built | 43,199 | 26,256 |
| No forecast issued before cutoff | 1 | 0 |
| No CLI label for the target day | 77 | 0 |
| No observation visible yet | 1 | 1 |
| **Rows kept** | **43,121** | **26,255** |

The 77 are events whose target day is one of stage 3's two missing CLI days
(2025-06-02/03) or falls past the configured range end. Dropped, never filled.

## Gate (c) — minimum per-row coverage — PROPOSED, AWAITING CONFIRMATION

**Nothing has been decided. No cut is applied.**
`features.min_window_coverage_frac` is `null`, and
`FeaturesConfig.require_coverage_cut()` raises rather than defaulting, so the
threshold cannot be resolved by accident. Stage 2's ≥40/48 comparison cut is
explicitly **not** this number (CLAUDE.md rule 12).

### The proposal

> Define coverage as **the share of the trailing 24 hours of bins a row is
> allowed to see that carry a temperature** — one rule, both models, computed
> only from data before the row's own cutoff. Set the minimum to **≥ 50%**.

### Why the window is "trailing 24h", not "the day"

A per-day rule cannot be applied causally to the day-of model. Filtering an
9:00 AM row on how well-covered the *whole* day turned out selects training
rows using post-cutoff information: it does not leak temperature, but it means
the model is trained on a population it cannot identify at prediction time.
The trailing-24h window is the same for every row, is always 48 bins, is
strictly backward-looking, and every observation feature in the table is
computed inside it — so it measures the integrity of exactly what it governs.

### Evidence — coverage vs. whether the features are usable at all

Share of rows whose observation features are **null**, i.e. unusable rather
than merely noisy:

| coverage band | day-before rows | 24h max null | trend null | prev-day max null | obs staleness |
|---|---|---|---|---|---|
| 0% | 513 | 100% | 100% | 90.1% | 206h |
| 1–25% | 898 | 0% | 5.1% | 34.9% | 0h |
| 25–50% | 1,569 | 0% | 7.0% | 18.4% | 0h |
| 50–65% | 4,683 | 0% | 3.0% | 2.1% | 0h |
| 65–75% | 1,863 | 0% | 4.4% | 2.3% | 0h |
| 75–90% | 7,944 | 0% | 2.0% | 0.6% | 0h |
| 90–100% | 25,651 | 0% | 0.4% | 0.0% | 0h |

The break is between "0%" and everything else, and then a second, softer one at
50%: `prev_day_tmpf_max` is null on 34.9%/18.4% of rows below 50% coverage
against 2.1% just above it. Above 50% the curve is flat — there is no third
knee to buy by going higher.

Independently, on stage 1's own day-level series, the observed daily max's
fidelity to the CLI label collapses below roughly half a day of bins: mean
error −8.67 °F at 1–12 populated bins, −2.70 °F at 13–24, −1.12 °F at 25–30,
then −0.12 °F at 31–36 and flat thereafter (96.1% within 1 °F).

### What each candidate costs

| threshold | day-before rows | day-of rows | day-of target days kept (2023 / 2024 / 2025) |
|---|---|---|---|
| no cut | 43,121 (100%) | 26,255 (100%) | 365 / 366 / 363 |
| ≥ 25% | 41,805 (96.9%) | 22,559 (85.9%) | — |
| **≥ 50%** | **40,496 (93.9%)** | **21,539 (82.0%)** | **282 / 341 / 344** |
| ≥ 65% | 35,458 (82.2%) | 18,212 (69.4%) | 246 / 328 / 336 |
| ≥ 75% | 33,880 (78.6%) | 17,115 (65.2%) | 243 / 326 / 332 |
| ≥ 90% | 25,651 (59.5%) | 12,295 (46.8%) | — |

**The trade-off, stated plainly.** ≥50% costs 6% of day-before rows and 18% of
day-of rows and removes the band where `prev_day_tmpf_max` is missing on a
third of rows. Going to ≥65% costs a further 12 points of day-before rows and
13 of day-of rows and buys no measurable improvement — the null rates are
already flat. The argument against ≥50% is that it is the *looser* end and
leaves noisy-but-present rows in; the counter is that the table reports
`obs_coverage_24h` on every row, so a model that turns out to be sensitive can
tighten at training time without a rebuild.

At every candidate the only month that empties is **2023-11** — the month
missing from the 1-minute archive entirely, which is decision (b). No other
month drops below 5 retained days at any threshold, so the seasonal mix
survives the cut.

### Not decided here

(a) and (b) sit downstream of (c) and are **untouched**. They are not evaluated
in this document and no analysis in it should be read as answering them.

## A correction to the truncation-bound caveat

[STATE.md](STATE.md#the-hard-downstream-rule) carries a prior measurement that
a plain running max exceeded the official high on **1.1% of days, worst
+4.4 °C**. Re-measured on this project's own series (end-of-day running max vs
CLI label, 780 well-formed days):

- The running max **exceeds** the label on **31.4%** of days — far more often
  than 1.1%.
- But 232 of those 245 exceedances are **exactly +1 °F**: stage 1's `tmpf_max`
  is a max of 1-minute readings while CLI is a whole-degree official value, so
  a systematic +1 °F offset is the normal case, not a defect.
- The *hazardous* tail matches the prior number closely: **≥2 °F on 1.67%** of
  days, **≥4 °F on 0.38%**, worst **+19 °F**.

**The conclusion is unchanged and reinforced.** The running max is kept as a
feature and is never used as a truncation bound anywhere in this stage. Nothing
was built toward truncation.

## Layout

| Path | Role |
|---|---|
| [config.yaml](../config.yaml) | `features:` block — lag, cutoffs, windows, product, the null (c) threshold |
| [src/wx/features/config.py](../src/wx/features/config.py) | YAML → frozen dataclass; refuses to invent (c) |
| [src/wx/features/availability.py](../src/wx/features/availability.py) | **The causality boundary.** Read this first |
| [src/wx/features/utc.py](../src/wx/features/utc.py) | One canonical UTC dtype, so joins cannot fail on tz provenance |
| [src/wx/features/triggers.py](../src/wx/features/triggers.py) | When each model runs — event-driven vs hourly |
| [src/wx/features/observed.py](../src/wx/features/observed.py) | Grid summaries, then a backward join per cutoff |
| [src/wx/features/forecast.py](../src/wx/features/forecast.py) | Freshest issued forecast, and the rest-of-day max |
| [src/wx/features/assemble.py](../src/wx/features/assemble.py) | Join, attach the CLI label, report the intersection |
| [src/wx/features/validate.py](../src/wx/features/validate.py) | Causality + rule-1 assertions, printed report |
| [scripts/build_features.py](../scripts/build_features.py) | Entry point |

### Inspection views (CLAUDE.md rule 10)

`python scripts/inspect_views.py --views feature_coverage feature_freshness feature_information`

- **`feature_coverage`** — per-row coverage distribution and what each candidate
  threshold would cost. This is the gate (c) evidence.
- **`feature_freshness`** — forecast age through the day: `txn` going
  monotonically stale after 2 AM against the rest-of-day `tmp` max resetting on
  each cycle.
- **`feature_information`** — how much of the official high is still to come,
  hour by hour. The median reaches 0 at about 2 PM local standard.

### One note on tz provenance

A parquet round-trip returns `datetime64[us, UTC]` carrying `pytz.UTC`, while
`tz_localize("UTC")` produces the same dtype string carrying
`datetime.timezone.utc`. They compare unequal and `merge_asof` refuses the join
with `incompatible merge keys ... must be the same type`, which is a confusing
error for a provenance difference rather than a data difference. Every
timestamp entering this stage goes through `wx.features.utc.canonical` so the
joins that enforce causality cannot fail for a reason unrelated to time.
