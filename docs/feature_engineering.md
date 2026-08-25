# Stage 4 — Feature engineering

Builds two causal feature tables over stages 1–3's outputs. Nothing is fetched:
this stage is derived-layer only and replays the processed tables, so it is
`--no-fetch` by construction and costs the upstream services nothing.

> **STATUS: (c) is RESOLVED and applied. (a) and (b) remain UNRESOLVED.**
> Decision (c) was confirmed at the gate at **≥ 50%**, after an explicit
> reframing of its unit from per-calendar-day to per-row — see
> [Gate (c)](#gate-c--minimum-per-row-coverage--resolved-at-50). (a) and (b)
> are deliberately untouched: both sit downstream of (c), and (b) is only
> reachable once (a) lands.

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
| Rows (post-cut) | **37,434** | **21,539** |
| Rows per target day | ~36 (thins with the data) | 24 |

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
| Collapsed duplicate instants (below) | 3,221 | 0 |
| Rows assembled | 39,900 | 26,255 |
| Removed by decision (c)'s ≥50% cut | 2,466 | 4,716 |
| **Rows delivered** | **37,434** | **21,539** |

The 77 are events whose target day is one of stage 3's two missing CLI days
(2025-06-02/03) or falls past the configured range end. Dropped, never filled.

## Gate (c) — minimum per-row coverage — RESOLVED at ≥50%

**Confirmed at the gate, session 5. Applied by default**; `--no-coverage-cut`
rebuilds unfiltered to audit exactly what the cut removes (this stage fetches
nothing, so either rebuild costs under a second).

### The reframing — stated explicitly, then confirmed

STATE.md wrote (c) as a *"minimum per-**day** coverage threshold for a valid
label-day"*. That phrasing carries an implicit assumption — **one training
example per calendar day** — which the two-regime model shape breaks: a
calendar day now contributes ~36 day-before rows and 24 day-of rows, with
different information sets. **(c) was therefore reframed from per-day to
per-row, and that reframing was confirmed at the gate rather than assumed.**

Three reasons per-row is the right unit, not merely the convenient one:

1. **A per-day rule is not implementable causally for the day-of regime.** To
   filter a 9 AM row on the day's total coverage you must know how covered the
   afternoon *turned out* — information from after that row's own cutoff. No
   temperature leaks, but the training population becomes one that cannot be
   identified at prediction time: at 9 AM a live system does not know the feed
   will die at noon. That is rule 4's information boundary applied to row
   selection instead of to features.
2. **Coverage varies within a day, so a per-day rule is forced into a wrong
   answer either way** — on a day whose feed dies at noon it must either keep
   the corrupted 8 PM row or discard the sound 9 AM one.
3. **A per-day rule would mean two different things** — D−1's day for
   day-before, D's day for day-of — divergent semantics across two tables built
   from the same sources, which rule 8 exists to discourage.

**What the reframing costs:** per-row no longer directly answers *"is this a
valid label-day"*, which is what (a) needs. The translation back to days is
therefore given below rather than left implicit.

### The rule

> Coverage is **the share of the trailing 24 hours of bins a row may see that
> carry a temperature** — 48 bins, identical for both regimes, strictly
> backward-looking. Minimum **≥ 50%**.

Every observation feature in the table is computed inside that window, so it
measures the integrity of exactly what it governs.

### Evidence — where the improvement stops

Share of rows whose observation features are **null**, i.e. unusable rather
than merely noisy (day-before regime):

| coverage band | rows | 24h max null | prev-day max null | obs staleness |
|---|---|---|---|---|
| 0% | 513 | 100% | 90.1% | 206h |
| 1–25% | 898 | 0% | 34.9% | 0h |
| 25–50% | 1,569 | 0% | 18.4% | 0h |
| **50–65%** | 4,683 | 0% | **2.1%** | 0h |
| 65–75% | 1,863 | 0% | 2.3% | 0h |
| 75–90% | 7,944 | 0% | 0.6% | 0h |
| 90–100% | 25,651 | 0% | 0.0% | 0h |

The curve is flat above 50% — a tighter cut buys nothing measurable.
Independently, on stage 1's day-level series the observed max's fidelity to CLI
collapses below about half a day of bins: mean error −8.67 °F at 1–12 populated
bins, −2.70 at 13–24, −1.12 at 25–30, then −0.12 at 31–36 and flat after.

### Translated back into calendar days

"Decisive hours" = a day-of row surviving in 10 AM–4 PM local standard **and** a
day-before row surviving after 6 PM on D−1.

| threshold | day definition | 2023 | 2024 | 2025 | total |
|---|---|---|---|---|---|
| no cut | day-of ≥1 row | 365 | 366 | 363 | 1,094 |
| **≥ 50%** | day-of ≥1 row | 282 | 341 | 344 | **967** |
| | day-of ≥18 of 24 rows | 231 | 308 | 315 | **854** |
| | both regimes, decisive hours | 235 | 315 | 317 | **867** |
| ≥ 65% | day-of ≥1 row | 246 | 328 | 336 | 910 |
| | day-of ≥18 of 24 rows | 143 | 262 | 267 | **672** |
| ≥ 75% | day-of ≥18 of 24 rows | 130 | 249 | 247 | 626 |

**The day-level view is what settled it against ≥65%.** At the row level ≥65%
looked like a 13-point cost; at the day level it removes **21% of the days that
keep most of their clock** (854 → 672) and fragments 2023 badly — whole
retained days fall from 218 to 117, median rows per retained day from 24 of 24
to 22 of 24. It removes scattered hours from many days rather than whole days,
which the row-level percentages hid.

### The cut is hour-neutral — checked, not assumed

If the cut preferentially discarded afternoon rows it would strip exactly the
hours in which the daily maximum occurs. Measured at ≥50%, day-of retention is
flat across all 24 hours; afternoon-minus-overnight skew is **−0.6% (2023),
+0.9% (2024), −0.1% (2025)**. This extends STATE.md's raw-bin hour-uniformity
finding to the *derived* rule, and it is a check the per-day framing could not
have posed.

### Rejected

**Stage 2's ≥40/48 report cut** — a per-day analysis convenience for one
report, rejected on its own terms (rule 12), not adopted by resemblance.
**≥65% and above** — no measurable benefit, 21% of well-covered days lost.
**No cut at all** — would retain 513 day-before and 3,096 day-of rows whose
trailing window is literally empty and whose observation features are 100%
null.

### Not decided here

(a) and (b) sit downstream of (c) and are **untouched**.

## Two defects the post-cut sample review found

Both were found by inspecting real rows rather than aggregates, and both are
fixed. Recorded because each was invisible in every summary table.

**1. Forecast triggers were inert, and duplicated rows.** An NBM cycle time is
a whole hour and stage 1's bins close on the hour and half hour, so a run
issuance almost always coincides with a bin close — producing two rows at the
same instant with an **identical** feature vector, double-weighting it. Worse,
because forecast availability is tested with a strict `issue_time < cutoff`,
**no forecast-trigger row could see the run that triggered it** (median
forecast age on those rows: 6.0h — they carried the *previous* cycle). 3,062 of
3,581 such rows (85.5%) were exact duplicates. Coincident rows are now
collapsed into one, with `trigger` recording that both events fired
(`forecast+observation`). **The underlying availability question is left open**
— see below.

**2. The running max vanished whenever the last bin was empty.** `cummax`
returns NaN at every position whose own value is NaN, so
`day_tmpf_max_so_far` was null whenever the newest visible bin happened to be
an empty one — while `day_bins_so_far` correctly reported bins already seen.
This hit **11.1% of day-of rows**, on the single most important feature for
that regime. Fixed by carrying the running max forward *within the day*. This
is not rule-7 filling: an empty bin contributes nothing to a max, so the max is
unchanged, not unknown — the bin itself is still null.

The same inspection showed `obs_tmpf_trend_{N}h` null on 14.5% of day-of rows
despite a known reading being in hand, for the same reason. It is now the last
**known** reading minus the trailing mean, rather than the matched bin's own
value.

## OPEN — forecast availability at the cycle instant

Not resolved, and it needs a decision before the day-before model's event
trigger means what it says.

The archive records each NBM run's **cycle** time (01/07/13/19Z), not its
transmission time, and the real bulletin lands some minutes later.
`min_forecast_age_hours: 0.0` with a strict `<` test currently means a row
cutting off exactly at a cycle instant cannot see that cycle — which is
precisely the forecast-trigger rows, and why they are inert. The options:

- **Treat the cycle time as the availability time** (`<=`). The trigger then
  delivers the new run. Optimistic: a live system would not hold the bulletin
  at exactly 01:00Z.
- **Set a positive `min_forecast_age_hours` and fire the trigger at
  `issue_time + lag`.** Correct in shape, but any specific lag is invented —
  the transmission delay has not been measured, and rule 6 bans inventing
  precision a source does not give.
- **Drop the forecast trigger**, leaving the day-before model observation-driven
  only. Contradicts the stated model shape.

Until this is settled the day-before regime effectively updates on observations
alone, and 519 forecast-trigger rows survive only because they fall inside an
observation gap.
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
