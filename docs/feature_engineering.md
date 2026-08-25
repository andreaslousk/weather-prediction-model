# Stage 4 — Feature engineering

Two causal feature tables, one per model, built from stages 1–3's outputs and
nothing else. This stage touches no network and no raw file; it is always a
replay.

Claims below are tagged `verified-this-session` (measured in session 5) or
`carried-in-unverified` (taken from an earlier session's doc and not re-run).

---

## The two models, and why they are two tables

A feature row for target local day D freezes every input at its model's
**cutoff instant**. The two models have different cutoffs, so they have
different windows, so they have different tables:

| | day-before | day-of |
|---|---|---|
| Cutoff | local standard midnight opening day D | 12:00 local standard time on day D |
| Cutoff in UTC | D 05:00Z | D 17:00Z |
| Observed features | day D−1 and earlier only | day D−1 and earlier, **plus** day D up to the cutoff |
| Forecast features | runs issued < D 05:00Z | runs issued < D 17:00Z |
| Rows × columns | 1,096 × 74 | 1,096 × 84 |
| Output | `data/processed/KNYC_features_day_before.parquet` | `data/processed/KNYC_features_day_of_12lst.parquet` |

**They deliberately do not share a schema.** The day-of table's ten extra
columns are exactly the `today_*` block — day D's own observations up to the
cutoff — and the day-before table has no column the day-of table lacks
(`verified-this-session`). Forcing a common schema would fill the day-before
table with structurally-null `today_*` columns, where "this model cannot
causally have this" is indistinguishable from "this value is missing". That is
rule 8 applied across tables rather than across sources.

Building one table and splitting it later would be worse still: a column
computed under the looser cutoff leaks into the stricter model silently.

## Gate outcomes

### Gate (c) — minimum per-day coverage: **≥ 50% of the model's own window**

The threshold is measured against the knee in observed-max fidelity, not
inherited from stage 2's ≥40/48 analysis convenience (which STATE.md explicitly
warned against promoting). Observed daily max vs the CLI label, bucketed by
populated bins, `verified-this-session`:

| populated bins (of 48) | days | bias °F | MAE °F |
|---|---|---|---|
| 1–8 | 19 | −8.42 | 8.42 |
| 9–16 | 24 | −6.83 | 6.92 |
| **17–24** | 31 | −1.77 | 2.16 |
| 25–32 | 138 | −0.95 | 1.37 |
| 33–40 | 92 | +0.02 | 0.63 |
| 41–48 | 656 | +0.42 | 0.45 |

The error collapses across the 17–24 band and is roughly flat above it. 50% sits
at that knee.

**The threshold is applied to each model's own causal window, not to a fixed
48-bin day** — day D−1 for the day-before model (48 bins), day D before noon for
the day-of model (24 bins). `coverage_frac` therefore means the same thing in
both tables and the same 0.5 applies to both.

**The build drops nothing.** `coverage_frac`, `coverage_n_bins` and
`coverage_ok` are emitted on every row and the filter is applied at training
time from `features.min_coverage_frac`. Changing the threshold needs no rebuild,
and no day ever disappears without appearing in a report.

Days meeting it (`verified-this-session`):

| | 2023 | 2024 | 2025 | trainable rows (coverage + a CLI label) |
|---|---|---|---|---|
| day-before | 253 | 321 | 328 | **900** of 1,096 |
| day-of | 216 | 306 | 307 | **828** of 1,096 |

**Why not afternoon coverage instead.** It is reported (`*_peak_n_bins`) but
never used as the threshold. Whole-day and afternoon coverage disagree on ~120
days, and afternoon-only fails outright: 2023-01-26 had all 20 peak bins
populated, observed max 45 °F, CLI max 57 °F — the true peak fell in the
unobserved 00:00–07:00 LST window. 12.5% of maxima occur before 10 LST
(`verified-this-session`).

### Gate (a) — **keep 2023, coverage flag only**

2023 is a thinner year, not a different one. NBM's error against CLI, using the
freshest available txn-max (07Z run, +17h), `verified-this-session`:

| year | days | bias °F | MAE °F | sd |
|---|---|---|---|---|
| 2023 | 365 | −0.43 | 1.82 | 2.42 |
| 2024 | 366 | −0.35 | 1.86 | 2.34 |
| 2025 | 362 | −0.42 | 1.85 | 2.49 |

Statistically indistinguishable, with a consistent seasonal pattern and a
comparable label distribution. Keeping 2023 adds 253 day-before rows — 28% of
the sample — plus a third year of seasonal variation.

Decisive context: **the forecast side is 100% available on all 1,096 days at
every cutoff tested** (`verified-this-session`). 2023's gaps cost only the
*secondary* observed input, while the dominant NBM input is untouched.

Mechanism: the `coverage_frac` feature from gate (c). **No sample weighting** —
that would be a second free parameter tuned before the model it serves exists.

Rejected: narrowing to 2024–2025 buys ~15 points of observed-side coverage for
28% of the sample and a year of seasonal range.

### Gate (b) — **do not backfill 2023-11**

The premise recorded in STATE.md — "ISD is the higher-resolution archive" —
does not hold for this station-month. NCEI ISD `72505394728`
(confirmed `NY CITY CENTRAL PARK, NY US`, call sign `KNYC`)
has all 30 days of 2023-11, but as **hourly METARs**, `verified-this-session`:

| | |
|---|---|
| Rows in 2023-11 | 812 |
| Report types | FM-15 (routine) 719 · FM-16 (special) 62 · SOD 30 · SOM 1 |
| Median inter-observation gap | **60 minutes** |
| Observations per day | ~25 |
| Valid temperatures | 781 of 812 |

That is the coarser METAR content STATE.md said should *not* be the source,
reached through a different door.

A second consequence makes it moot regardless: `resample.min_obs_per_bin` is 5,
so an hourly stream yields **1 observation per 30-minute bin and zero populated
bins**. The backfill cannot reach the derived table at all without also
weakening that QC rule for one month. Those 30 days already fail gate (c) with
zero bins.

Rejected: backfilling with a lowered `min_obs_per_bin` mixes a second provider
and a 60-minute cadence into a 30-minute series, so `tmpf_max` and `n_obs` would
mean different things in that month than everywhere else — the rule-8 union
problem inside a single column. Also rejected: degrading the whole series to
hourly to make the providers commensurable.

---

## The finding that shaped the day-of model

> **NBM emits a `txn` maximum for local day D only from the (D−1) 13Z and 19Z
> runs and the D 01Z and 07Z runs.** The 13Z and 19Z runs *on* day D carry no
> txn-max for the day already underway — their nearest is D+1, at leads 35h and
> 29h.

`verified-this-session`, in-sample across 2023–2025. Minimum lead carrying a
txn-max, by run hour: 01Z → 23h, 07Z → **17h**, 13Z → 35h, 19Z → 29h.

So the freshest txn-max for day D is always the 07Z run at +17h, **whatever the
cutoff**. A day-of model gains nothing over a day-before model on `txn`. What it
does gain is:

1. **day D's own observations** up to the cutoff, and
2. **the hourly `tmp` series**, which the D 13Z run refreshes at 13/16/19 LST —
   across the afternoon peak.

`src/wx/features/forecast.py` therefore **selects twice**: the freshest run that
actually carries a txn-max, and the freshest run overall for the hourly fields.
Selecting once would hand the day-of model a stale forecast and hide the
difference. `fc_txn_lead_hours_*` is emitted so the staleness is visible in the
table. Rendered as the `feature_freshness` view.

### The same pattern governs the period aggregates

`p12` and `q12` describe the twelve hours **ending** at their valid time, so a
13Z run cannot supply the period that began at 12Z. Measured: populated on 100%
of txn-max rows and on **1 of 1,096** day-of peak-hour rows
(`verified-this-session`). They are read from the txn-max row, which carries the
daytime period (12Z–00Z, i.e. 07–19 LST).

Taking them from the hourly block was tried first and produced a 99.9%-null
column — exactly the structurally-null field rule 8 exists to keep out.

### Why 12 LST

The cutoff was confirmed at the gate against single-feature MAE vs the CLI label
(`verified-this-session`; these are feature diagnostics, **not** model results —
a plain `max()` is a crude combiner):

| cutoff LST | observed running max | NBM remaining-hours tmp | max of both | 07Z txn baseline |
|---|---|---|---|---|
| 06 | 8.75 | 2.32 | 2.04 | **1.84** |
| 09 | 6.99 | 2.36 | 2.01 | **1.84** |
| **12** | 2.57 | 2.36 | **1.52** | 1.84 |
| 15 | **1.24** | 6.07 | 1.67 | 1.84 |

12 LST is the first cutoff at which the day-of information set beats the
day-before baseline. Before it, too few days have peaked (13% by 09 LST); after
it, NBM's remaining-hours guidance has largely expired. 87.5% of maxima occur at
≥10 LST, 37% of days have realised their max by 12 LST.

---

## The causality trap in the previous day's label

Yesterday's high is an obvious feature — and at the **day-before** cutoff it does
not exist yet. The CLI bulletin reporting day D−1 is transmitted a median 1.35h
*after* the local standard midnight that closes it (`carried-in-unverified`,
from stage 3), which is *after* the day-before model's cutoff and *before* the
day-of model's.

`src/wx/features/labels.py` does not trust that distribution. It compares each
bulletin's real `issue_time_utc` against the row's own cutoff. Result
(`verified-this-session`):

| | prev-day CLI label in hand at cutoff |
|---|---|
| day-before | **2 of 1,096 (0.2%)** |
| day-of | **1,090 of 1,096 (99.5%)** |

`prev1_label_available` is emitted alongside the value, so "not yet transmitted"
stays distinguishable from "no bulletin exists".

**The two day-before rows are real, not a bug.** Two of 1,094 bulletins (0.18%)
were transmitted before their own day closed: 2025-06-18 at 20:32Z and
2025-11-13 at 21:36Z. Both had already captured their day's peak — the observed
max *after* each bulletin was issued is lower than the value it reported (79 <
83 and 49 < 51, `verified-this-session`) — so neither is a preliminary value that
was later revised. Gating on the stored `issue_time_utc` is correct in any case:
stage 3 keeps the latest transmission, so that timestamp is when the stored
value became available.

---

## Causality self-checks

`src/wx/features/validate.py` raises `CausalityError` rather than printing, and
checks against the **source tables** rather than the feature table's own
columns, so a bug in the build cannot vouch for itself. All pass
(`verified-this-session`):

| check | day-before | day-of |
|---|---|---|
| Built observed column equals a recomputation filtered on `< cutoff` | 1,095 days | 1,095 days |
| That filter changes nothing (D−1 closes before the cutoff) | ✓ | n/a |
| That filter changes something (the intraday cutoff bites) | n/a | 680 days |
| No `today_*` column present | ✓ | n/a (expected) |
| Every forecast used was issued before the cutoff | 3 columns × 1,096 rows | 3 columns × 1,096 rows |
| Day D's own CLI bulletin post-dates the cutoff | by ≥ 15.53h | by ≥ 3.53h |
| `prev1_label_available` matches archived issue times | ✓ | ✓ |

The last two matter most. If day D's own bulletin ever preceded the cutoff, the
**target** would be readable at prediction time and every downstream metric
would look excellent while meaning nothing.

`_differs` treats two nulls as equal on purpose: a plain `!=` reports NaN != NaN
as a difference, which flagged every observation-free day as a violation — a
false alarm loud enough to train someone to ignore the check.

### Leak canary

On trainable rows, no feature correlates with the target above 0.995 except
`prev1_label_tmax_f` in the day-before table, where it is non-null on **2 rows**
and any two points correlate perfectly. Checked directly rather than assumed:
the column matches day D−1's CLI value on 1,089 of 1,089 day-of rows, at
correlation 0.911 — ordinary day-to-day persistence, not a leak
(`verified-this-session`). Highest exact-equality with the target is
`today_tmax` at 26.9%, which is a forecast being right, not a copy.

---

## Widening the stage 2 table

Stage 2 anticipated this session and left sky cover, wind, solar and
precipitation in the raw layer. `wx.forecast.build.VALUE_COLUMNS` now carries
`sky`, `wsp`, `wdr`, `gst`, `sol`, `p12`, `q12` alongside the original six.

- **Rule 8 preserved**: all 72 cached raw months carry all 7 names for **both**
  NBS and NBE (`verified-this-session`). `vis`, `cig`, `p06` and `t03` remain
  excluded — they are NBS-only and would reintroduce the union problem.
- **Rule 5 preserved**: this was a `--no-fetch` replay. No network, no raw file
  touched, 201,445 rows before and after, and **every pre-existing column
  byte-identical** (`verified-this-session`).

Wind direction is carried into features as `fc_peak_wdr_cos` / `fc_peak_wdr_sin`
rather than degrees: averaging 350° and 10° gives 180°, the opposite heading.

---

## Run it

```bash
python scripts/build_features.py                 # both models
python scripts/build_features.py --model day_of  # one
```

No `--no-fetch` flag exists: this stage reads only `data/processed/`, never the
network and never the raw layer, so every run is already a replay. Rebuilding
twice produces byte-identical parquet (`verified-this-session`).

## Layout

| File | Responsibility |
|---|---|
| `src/wx/features/config.py` | typed view over `features:` in config.yaml |
| `src/wx/features/windows.py` | **cutoff arithmetic — rule 4 lives here** |
| `src/wx/features/observed.py` | observed aggregates over a causal window |
| `src/wx/features/forecast.py` | forecast selection; the two-selection rule |
| `src/wx/features/labels.py` | the target, and the causal previous-day label |
| `src/wx/features/build.py` | assembly, per model |
| `src/wx/features/validate.py` | causality assertions and the coverage report |
| `scripts/build_features.py` | the entry point |

`windows.py` computes the cutoff and nothing else does, for the same reason
`wx.dayboundary` exists: the offset is negative, and a sign error moves every
cutoff ten hours while still producing a plausible table. Bins are left-closed,
so the comparison is `< cutoff` throughout — `<=` would leak thirty minutes.

## Output schema

Shared by both tables:

| Column | Meaning |
|---|---|
| `local_day` | target local standard day (the key) |
| `model` | `day_before` or `day_of` |
| `cutoff_utc` | the instant this row's information freezes |
| `tmax_f` | **the target** — CLI daily max (rule 1) |
| `label_issue_time_utc`, `label_product` | which bulletin carried it |
| `coverage_frac`, `coverage_n_bins`, `coverage_ok` | gate (c), emitted not applied |
| `lag{1,2,3}_*` | whole-day observed aggregates for D−1, D−2, D−3 |
| `fc_txn_{nbs,nbe}` | freshest pre-cutoff NBM daily max |
| `fc_txn_lead_hours_*`, `fc_txn_issue_*` | its staleness, made visible |
| `fc_txn_prev_*`, `fc_txn_delta_*` | run-to-run revision |
| `fc_txn_spread_models` | NBS − NBE disagreement |
| `fc_xnd_*`, `fc_p12_*`, `fc_q12_*` | spread and 12h precip, from the txn row |
| `fc_peak_*` | freshest pre-cutoff hourly fields over the peak window |
| `prev1_label_tmax_f`, `prev1_label_available` | yesterday's CLI max, if published |

Day-of only: `today_tmax`, `today_tmin`, `today_tmean`, `today_t_last`,
`today_dwpf_mean`, `today_sknt_mean`, `today_pres1_mean`, `today_n_bins`,
`today_coverage_frac`, `today_peak_n_bins`.

**`tmpf_max` appears throughout as an input** (`lag1_tmax`, `today_tmax`). That
is what rule 1 permits and what it bans are different things: it is a feature,
never the target. Nothing in this stage produces a `y` from anything but CLI.

## No fabrication

34 of 74 day-before columns and 44 of 84 day-of columns carry at least one null.
Nothing is filled, interpolated, smoothed or carried forward. The largest
blocks are `lag3_*` (136 rows, 12.4%) and `today_*` (158 rows, 14.4%) — days
whose lagged or pre-cutoff window held no observation at all.

`prev1_label_tmax_f` is 99.8% null in the day-before table. **That is the
finding, not a defect** — see the causality trap above. Do not "fix" it.

## Views

`python scripts/inspect_views.py --views feature_coverage feature_freshness feature_skill`

| View | Shows |
|---|---|
| `feature_coverage` | gate (c): days meeting the threshold, by model and year |
| `feature_freshness` | the txn-max floor at +17h vs the hourly series |
| `feature_skill` | what each information set is worth, before any model |

## What this stage did not do

No model, no backtest, no trading logic, no real-time path. The tables are
training inputs only, built from three archives that all lag real time.

Open, and deliberately not resolved here:

- **The mechanism for using `coverage_ok`.** It is emitted; whether training
  filters on it, weights by `coverage_frac`, or feeds it as a feature is a
  modelling decision.
- **Whether 12 LST is the right cutoff for the chosen model.** It was confirmed
  against single-feature diagnostics, which is the best evidence available
  before a model exists. A second cutoff is one config change and one rebuild.
- **Ensemble members** remain absent (stage 2). `fc_txn_spread_models` is a
  two-point disagreement, not a distribution; `tsd`/`xnd` still assume normality.
