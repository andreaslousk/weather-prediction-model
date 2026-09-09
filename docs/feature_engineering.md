# Stage 4 — Feature engineering

Builds **one causal feature table** over stages 1–3: one row per local-standard
hour, carrying two training targets. Nothing is fetched — this stage is
derived-layer only and replays the processed tables, so it is `--no-fetch` by
construction and costs the upstream services nothing.

> **STATUS: (a), (b) and (c) are all RESOLVED**, each at its own gate, in that
> dependency order. Outcomes and evidence: (c) below; (a) and (b) in
> [STATE.md](STATE.md).

## Run it

```bash
python scripts/build_features.py                    # build the table
python scripts/build_features.py --no-coverage-cut  # audit what the cut removes
```

## The shape — one table, two targets

Every local-standard hour in range produces exactly one row. That row's
features are simply **everything causally available as of that hour**, and the
same row serves both training targets:

| Column | Meaning |
|---|---|
| `tmax_f_today` | the official CLI maximum for the row's **own** local day |
| `tmax_f_tomorrow` | the official CLI maximum for the **next** local day |

Both come only from stage 3's CLI table (CLAUDE.md rule 1). The running
observed max is a **feature** in both framings — never a target, and never a
truncation bound.

| | |
|---|---|
| Rows built | 26,304 hourly cutoffs |
| Rows delivered | **21,539 × 68** |
| Usable for both targets | 21,491 |
| Usable for one target only | 24 (`today`) / 24 (`tomorrow`) |
| Dropped for no label on **either** target | 24 (stage 4b — see below) |

**No row is filtered by hour.** An early-morning row is a legitimate input for
both targets: trailing observations and an issued forecast are informative
however little of the target day has materialised. The only cut applied is
decision (c)'s coverage cut, which is a data-integrity rule and is hour-neutral
by measurement.

### Why this replaced a two-table design

This stage first built two tables — a day-before table (event-driven rows
during D−1) and a day-of table (hourly rows during D) — with different row
shapes and separate column sets. The single table is **not a merge of those
two**. It is one feature definition evaluated hourly, which is possible because
the features a row may causally see do not depend on which day is being
predicted. That removes the rule-8 question entirely: there is one feature set,
reused, rather than two column sets stitched together.

Two measured findings drove it:

- **The event-driven cadence was buying redundancy, not signal.** It produced
  ~36 rows a day against a fixed clock's 24, while covering essentially the
  same days (966 vs 962 target days retained). It also self-selected onto
  well-covered periods, because a row could only exist where an observation had
  arrived — a fixed clock samples outages too, which is why measured per-row
  coverage is lower and more honest (73.8% vs 86.0% pre-cut).
- **The forecast triggers were inert.** See
  [the availability rule](#the-forecast-availability-rule) — under a strict
  `issue_time < cutoff` test, no forecast-triggered row could see the run that
  triggered it.

## The causality boundary

CLAUDE.md rule 4. One implementation, in
[src/wx/features/availability.py](../src/wx/features/availability.py).

**Observations — a bin is not readable until it has closed.** Stage 1's bins
are left-labelled and left-closed: the bin stamped 14:00 covers
`[14:00, 14:30)`, so a row whose cutoff is 14:00 may read bins stamped up to
**13:30**. That is `features.observation_lag_bins`, which config load refuses
to let drop below 1 — a lag of 0 leaks half an hour of the future into every
row and still produces a table that looks entirely plausible.

**Forecasts — the test is on `issue_time`, never `target_time`.** A forecast's
target is by construction in the future of its issue (rule 6 asserts lead > 0),
which is exactly why filtering on the wrong one hands the model the answer.

**Archive lag is deliberately not modelled.** An observation exists once its
bin closes and a forecast exists once its cycle is issued. These are training
sources with no real-time path (rule 10), so there is no live feed whose
latency the cutoffs would have to match.

### Verified per target, independently

Causality holds by construction here — every feature is "as of the cutoff", and
the cutoff precedes both target days' remaining hours. But *"it should carry
over"* is not something this project accepts in place of a check, so each
target is asserted separately on every build against its own day:

| | `today` | `tomorrow` |
|---|---|---|
| Cutoff before the target day ends | 21,539 / 21,539 | 21,539 / 21,539 |
| Cutoff sits … before that day ends | 1–24h | 25–48h |
| Rows that can read **any** observation of the target day | 20,684 | **0** |
| Forecasts all issued before the cutoff | yes | yes |

The `tomorrow` target is **strictly blind to its own day**: the largest value of
`obs_visible_through − tomorrow's midnight` across the whole table is
**−1.5h**, i.e. always negative.

Independently brute-force re-verified against stage 1 on 1,500 random rows,
recomputing features from the raw series without using any of this stage's
code: **0 mismatches** on `obs_tmpf_max_24h`, `obs_bins_24h` and
`day_tmpf_max_so_far`, and 0 rows reading at or after their own cutoff.

## The forecast availability rule

> **A run counts as available to a row only once a later NBM cycle has already
> fired.**

The archive records each run's **cycle** time (01/07/13/19Z), not the time its
bulletin was transmitted, and the bulletin lands some minutes later. Testing
`issue_time < cutoff` would hand a row a bulletin that had not been sent yet;
inventing a transmission lag would fabricate precision the source does not give
(CLAUDE.md rule 6). *"A later cycle has fired"* needs no measurement and no
invented constant — it is read straight off the archive's own cycle sequence,
so a **missing** cycle correctly defers availability to the next one that
actually exists rather than to a nominal +6h that never happened.

**Measured cost, `txn` against the CLI label — effectively free:**

| framing | newest-run MAE | previous-completed MAE | penalty |
|---|---|---|---|
| day-before (`tomorrow`) | 1.96 °F | 2.03 °F | **+0.067 °F** |
| day-of (`today`) | 1.82 °F | 1.82 °F | **−0.002 °F** |

Against a ~2 °F baseline, six hours of forgone freshness removes the
transmission ambiguity for seven hundredths of a degree.

Resulting staleness: median run age 12.0h (`today`), 10.0h (`tomorrow`).

### The daily max freezes at 2 AM — so `tmp` carries the intraday signal

**Verified:** NBS's `txn` maximum for local day D is available only at leads
17, 23 … 71h, so the last run carrying one is **07Z on D — 2:00 AM local
standard**. Every later cutoff on D holds a *frozen* daily-max forecast.

The fix uses the same product and the same stage-2 columns — no new source, no
union: **`fcst_{target}_tmp_rest_max_f`**, the max forecast `tmp` over the part
of the target day still ahead of the cutoff. The hourly `tmp` fields run
3-hourly from lead 5h and refresh every cycle. It is a **different quantity**
from `txn` (a max of 3-hourly point forecasts under-samples a true daily max),
so it is carried *alongside*, never instead.

Present on 91.7% of rows for `today` and 100% for `tomorrow`. The absent 8.3%
are late-evening cutoffs where no forecast hour of the current day is still
ahead — structural and determinate, marked by `fcst_today_rest_first_target`
being null on exactly those rows.

`features.forecast_model: NBS` alone, per rule 8: NBE begins at lead 17h and
would be structurally absent on every day-of cutoff after mid-morning. NBE
remains an **anticipated widening** for a longer-horizon model, not a rejection.

## Output schema

`data/processed/KNYC_features_hourly.parquet` — 21,539 × 68.

| Group | Columns |
|---|---|
| Key | `local_day`, `hour_lst`, `cutoff`, `target_today`, `target_tomorrow` |
| Context | `hours_into_today`, `hours_until_tomorrow`, `day_bins_so_far`, `obs_coverage_24h` |
| Observation, latest | `obs_tmpf_f`, `obs_dwpf_f`, `obs_sknt_kt`, `obs_pres1_inhg`, `obs_bin`, `obs_age_h`, `obs_visible_through` |
| Observation, trailing | `obs_tmpf_max_{1,3,6,12,24}h`, `obs_tmpf_mean_{…}h`, `obs_tmpf_trend_{…}h` |
| Observation, day-relative | `day_tmpf_max_so_far`, `day_tmpf_min_so_far`, `prev_day_tmpf_max`, `prev_day_bins` |
| Coverage | `obs_bins_24h`, `obs_coverage_24h` |
| Forecast ×2 | `fcst_{today,tomorrow}_` + `txn_f`, `xnd_f`, `tmp_f`, `tsd_f`, `dpt_f`, `dsd_f`, `issue_time`, `target_time`, `lead_h`, `age_h`, `tmp_rest_max_f`, `tsd_rest_max_f`, `rest_issue_time`, `rest_first_target` |
| **Labels** | **`tmax_f_today`**, `label_product_today`, **`tmax_f_tomorrow`**, `label_product_tomorrow` |

`hour_lst`, `hours_into_today` and `hours_until_tomorrow` are carried so a model
conditioning on either framing does not have to re-derive it, and so the two
targets' very different lead structure is visible in the table rather than
implied by it.

A row missing **one** label is kept: it is still a valid example for the other
target, and dropping it would discard good rows. A row missing **both** labels
trains nothing and **is** dropped — 24 such rows, all on 2025-06-02, whose
`today` and `tomorrow` days are the two consecutive days absent from CLI
(stage 3). This drop was added in stage 4b; `build()` reports the count and
`validate.assert_every_row_trains_something` re-checks the invariant on the
finished frame (rule 7 — report, do not silently remove).

## Gate (c) — minimum per-row coverage — RESOLVED at ≥50%

**Confirmed at the gate. Applied by default**; `--no-coverage-cut` rebuilds
unfiltered.

### The reframing — stated explicitly, then confirmed

STATE.md wrote (c) as a *"minimum per-**day** coverage threshold for a valid
label-day"*. That phrasing assumes **one training example per calendar day**,
which this shape breaks: a calendar day contributes 24 rows with different
information sets. **(c) was reframed from per-day to per-row, and that
reframing was confirmed at the gate rather than assumed.**

Decisive reason: **a per-day rule is not implementable causally.** To filter a
9 AM row on the day's total coverage you must know how covered the afternoon
*turned out* — information from after that row's own cutoff. No temperature
leaks, but the training population becomes one that cannot be identified at
prediction time. Secondary reasons: coverage varies within a day, so a per-day
rule must either keep a corrupted evening row or discard a sound morning one;
and a per-day rule would have had to mean two different things under the old
two-table design.

### The rule

> Coverage is **the share of the trailing 24 hours of bins a row may see that
> carry a temperature** — 48 bins, strictly backward-looking. Minimum **≥50%**.

Every observation feature is computed inside that window, so it measures the
integrity of exactly what it governs. It is **target-independent by
construction** — coverage does not depend on which day is being predicted — so
both targets keep the same rows. Re-verified per target on every build.

### Evidence — where the improvement stops

Share of rows whose observation features are null (target `today`; `tomorrow`
is within 0.1 points at every band):

| coverage band | rows | prev-day max null | 24h max null |
|---|---|---|---|
| 0% | 3,109 | 89.2% | 100% |
| 1–25% | 671 | 21.8% | 0% |
| 25–50% | 1,309 | 13.1% | 0% |
| **50–65%** | 2,983 | **2.4%** | 0% |
| 65–75% | 1,309 | 1.8% | 0% |
| 75–90% | 4,577 | 0.5% | 0% |
| 90–100% | 12,295 | 0.0% | 0% |

Flat above 50% — a tighter cut buys nothing measurable. Independently, on stage
1's day-level series the observed max's fidelity to CLI collapses below about
half a day of bins: mean error −8.67 °F at 1–12 populated bins, −2.70 at 13–24,
−1.12 at 25–30, then −0.12 at 31–36 and flat after.

### Translated back into calendar days

| threshold | day-of ≥1 row | day-of ≥18 of 24 rows | both framings, decisive hours |
|---|---|---|---|
| no cut | 1,094 | 1,094 | 1,093 |
| **≥ 50%** | **967** (282/341/344) | **854** (231/308/315) | **874** (237/316/321) |
| ≥ 65% | 910 (246/328/336) | **672** (143/262/267) | 686 |
| ≥ 75% | 901 (243/326/332) | 626 (130/249/247) | 633 |

**The day-level view is what settled it against ≥65%.** At the row level ≥65%
looked like a 13-point cost; at the day level it removes **21% of the days that
keep most of their clock** (854 → 672) and fragments 2023 badly — whole
retained days fall from 218 to 117. It removes scattered hours from many days
rather than whole days, which the row-level percentages hid.

### Hour-neutral, and target-neutral — checked

Retention skew (10 AM–4 PM minus midnight–5 AM) is **+0.0%** for both targets,
and both lose the same 127 target days. Earlier, on the fixed-hourly shape
before the two targets were split out, per-year skew measured −0.5% (2023),
+0.9% (2024), −0.1% (2025).

### Rejected

**Stage 2's ≥40/48 report cut** — a per-day analysis convenience for one
report, rejected on its own terms (rule 12), not adopted by resemblance.
**≥65% and above** — no measurable benefit, 21% of well-covered days lost.
**No cut at all** — would retain ~3,100 rows whose trailing window is literally
empty and whose observation features are 100% null.

### What (c) settled for (a) and (b)

(a) and (b) were then taken at their own gates, in that order, and both are
resolved — see [STATE.md](STATE.md). (a) kept 2023 with `obs_coverage_24h` as
the mechanism and no sample weighting. (b) declined any backfill of the 2023
gap: NCEI ISD holds that month only at hourly cadence (median 60 min, 717 of
781 observations at :51 past the hour) and would populate **0 of 1,440**
30-minute bins under stage 1's `min_obs_per_bin: 5`, while NCEI's own ASOS
one-minute archive has no KNYC file for 2023-11 at all.

That decision required **no code change here**. The gap was already absent from
stage 1's output before this stage existed: 0 feature rows have a `local_day`
or a `target_today` in November 2023, and the single row with a
`target_tomorrow` there sits on 2023-10-31, drawing every feature from October
and its label from CLI.

The gap is also **wider than (b) assumed** — measured at 51 days 13 hours,
2023-10-30 11:30 to 2023-12-21 00:30 local standard, spanning three calendar
months. That is corrected in
[data_extraction.md](data_extraction.md#coverage--read-this-before-modeling),
which had recorded the same gap while attributing it to a 2025 date range. The
December portion was checked as well, so the "no source exists" finding covers
the whole gap: NCEI's one-minute pg2 page (the one carrying temperature) is
absent for 2023-12 entirely, and the pg1 file that does exist starts at
2023-12-21 00:32 — nothing for December 1–20. Detail in [STATE.md](STATE.md).

## Three defects found by inspecting real rows

Each was invisible in every summary table, and each is now a build-time
assertion rather than a number to be trusted.

**1. Trailing windows could belong to another instant.** Stage 1 omits absent
bins entirely rather than carrying empty ones, so `merge_asof` matched a row
whose boundary fell inside a gap to the last bin that *did* exist — and that
row silently inherited that bin's trailing-window summary, a window that had
ended hours or days earlier. Measured: a row at 8 PM on 2025-12-31, whose newest
observation was 33h old, reported `obs_bins_24h = 42` when its true trailing
24h held **zero** bins. That number is the numerator of `obs_coverage_24h` —
**the quantity decision (c) filters on** — so the cut was being applied against
overstated coverage on exactly the rows a coverage rule exists to catch. Fixed
by reindexing to a complete 30-minute grid before summarising, so every cutoff
boundary lands on a real grid position; the build now **asserts** the match is
exact. 13.1% of rows sit behind a stale observation and were at risk; 24 rows
had coverage overstated across the cut.

**2. The running max vanished whenever the last visible bin was empty.**
`cummax` returns NaN at every position whose own value is NaN, so
`day_tmpf_max_so_far` was null whenever the newest visible bin happened to be
an empty one — while `day_bins_so_far` correctly reported bins already seen.
This hit **11.1% of day-of rows**. Fixed by carrying the running max forward
*within the day*. Not rule-7 filling: an empty bin contributes nothing to a
max, so the max is unchanged, not unknown — the bin itself stays null. The same
cause nulled `obs_tmpf_trend_{N}h` on 14.5% of rows; it is now the last
**known** reading minus the trailing mean.

**3. Forecast triggers were inert and duplicated rows** (in the superseded
event-driven design). An NBM cycle time is a whole hour and stage 1's bins
close on the hour and half hour, so 3,062 of 3,581 forecast-trigger rows
(85.5%) were byte-identical duplicates of an observation row at the same
instant. Resolved at the source by the move to a fixed hourly clock plus the
previous-completed-cycle availability rule, rather than patched.

## A correction to the truncation-bound caveat

[STATE.md](STATE.md#the-hard-downstream-rule) carries a prior measurement that a
plain running max exceeded the official high on **1.1% of days, worst
+4.4 °C**. Re-measured here (end-of-day running max vs CLI label, 780
well-formed days):

- The running max **exceeds** the label on **31.4%** of days — far more often.
- But 232 of those 245 exceedances are **exactly +1 °F**: stage 1's `tmpf_max`
  is a max of 1-minute readings while CLI is a whole-degree official value, so
  a systematic +1 °F offset is the normal case, not a defect.
- The *hazardous* tail matches the prior number closely: **≥2 °F on 1.67%** of
  days, **≥4 °F on 0.38%**, worst **+19 °F**.

Conclusion unchanged and reinforced: the running max is a feature and is never
used as a truncation bound anywhere in this stage.

## Layout

| Path | Role |
|---|---|
| [config.yaml](../config.yaml) | `features:` block — lag, hours, windows, product, the (c) threshold |
| [src/wx/features/config.py](../src/wx/features/config.py) | YAML → frozen dataclass |
| [src/wx/features/availability.py](../src/wx/features/availability.py) | **The causality boundary.** Read this first |
| [src/wx/features/utc.py](../src/wx/features/utc.py) | Canonical UTC and local-day dtypes, so joins cannot fail on provenance |
| [src/wx/features/triggers.py](../src/wx/features/triggers.py) | One row per local-standard hour, and the two target days it serves |
| [src/wx/features/observed.py](../src/wx/features/observed.py) | Complete-grid summaries, then a backward join per cutoff |
| [src/wx/features/forecast.py](../src/wx/features/forecast.py) | The availability rule; daily max and rest-of-day, per target |
| [src/wx/features/assemble.py](../src/wx/features/assemble.py) | Join, attach both CLI labels, report the intersection |
| [src/wx/features/validate.py](../src/wx/features/validate.py) | Per-target causality and rule-1 assertions, printed report |
| [scripts/build_features.py](../scripts/build_features.py) | Entry point |

### Inspection views (CLAUDE.md rule 10)

`python scripts/inspect_views.py --views feature_coverage feature_freshness feature_information`

- **`feature_coverage`** — per-row coverage distribution, and labelled rows
  retained per hour for each target.
- **`feature_freshness`** — forecast age through the day under the
  previous-completed-cycle rule, and when a rest-of-day forecast still exists.
- **`feature_information`** — left: how much of *today's* high is still to come,
  hour by hour. Right: raw NBM daily-max error for both targets, which is the
  comparable difficulty measure. The left panel deliberately shows `today`
  only — the running max is of the row's own day, so "how much is still to
  come" is a question that only exists for the target that day *is*.

Stage 4b added two more, deliberately minimal:

- **`feature_summary_stats`** — one table: null% · mean · std · min/p25/p50/p75/max ·
  Spearman ρ vs both CLI labels, for every engineered feature. Carries the
  per-feature quality view and an early features-vs-label signal screen in one
  artifact.
- **`feature_nulls`** — a month × feature null-rate heatmap for the 20 features
  that ever null. Null rate **over time** is the one thing the table cannot
  show; a solid horizontal band on a feature that should be dense is a
  gap-staleness regression.

An earlier draft also built `feature_distributions` (a histogram per feature)
and `feature_label_signal` (a ρ bar chart + binned-mean panels); both were
dropped for volume at review — their content is in the table. Recorded in
[STATE.md](STATE.md#inspection-views-added--two-deliberately-minimal).

## Stage 4b — feature-table validation

Stage 4b added a standing test suite ([tests/](../tests/), `pytest`) that
codifies what stage 4 verified by hand, plus the two inspection views above.
It changed the build in exactly one way: **`assemble.build` now drops a row
that has no CLI label on either target** (24 rows, all 2025-06-02 — see the
shape table above). Everything else is a check, not a change.

### The trailing-window null gradient is expected, not a defect

`obs_tmpf_{max,mean,trend}_{1,3,6,12,24}h` null on **13.1 / 9.2 / 5.3 / 0.1 /
0.0 %** of delivered rows — monotone with the window. Mechanism, from
[observed.py](../src/wx/features/observed.py): each is a
`rolling("{N}h", closed="right", min_periods=1)` over the **complete** 30-minute
grid, so it is null only when *every* bin in the window is absent. An `N`-hour
window is `2N` bins (2 → 6 → 12 → 24 → 48). Post-(c)-cut a row has ≥24 of its
trailing 48 bins, but those can cluster in the older half, leaving the most
recent one or two empty — so a short window nulls far more often. `trend_Nh` is
`obs_tmpf_f − mean_Nh` and inherits the mean's null. Nothing is filled
(rule 7). Confirmed by recompute: `obs_tmpf_max_1h` is null on 99.9 % of the
rows whose two most-recent grid bins are both absent, and `_24h` never nulls
because no row has all 48 absent.

The suite covers the five areas the stage-4b kickoff scoped:

- **`test_causality_bruteforce`** — per target, recompute `obs_bins_24h`,
  `obs_tmpf_max_24h`, `day_tmpf_max_so_far`, `prev_day_tmpf_max` straight from
  stage 1/2/3 with plain pandas on a 500-row sample and diff against the
  pipeline; assert no observation or forecast timestamp ≥ cutoff, the
  previous-completed-cycle rule holds, and `tomorrow` is blind to its own day.
- **`test_gap_staleness`** — synthetic series with deliberate multi-day holes:
  a truly-empty trailing window reports empty, never inherits a stale summary;
  the running max survives one empty trailing bin; the grid-completeness
  assertion is live.
- **`test_coverage_regression`** — the (c) null-rate knee sits at 50%, the cut
  is hour-neutral (|skew| < 3%) and target-independent; `obs_coverage_24h`
  equals its bin count over 48; the delivered table clears the cut.
- **`test_schema`** — unique `(local_day, hour_lst)` key, every hour present
  pre-cut, targets are day / day+1, no row missing both labels, delivered
  shape.
- **`test_idempotency`** — `build()` deterministic, a fresh build equals the
  on-disk table, `--no-fetch` round-trips network-free, coverage cut a pure
  filter, `--no-coverage-cut` superset filters to the cut, build script
  round-trips.

### One note on dtype provenance

A parquet round-trip returns `datetime64[us, UTC]` carrying `pytz.UTC` while
`tz_localize("UTC")` produces `datetime.timezone.utc`; and local-day columns
come back as `datetime64[s]` where `pd.date_range` gives `datetime64[ns]`. Both
print identically, compare unequal, and make `merge_asof` refuse the join.
Every timestamp and day column entering this stage goes through
`wx.features.utc` so the joins that enforce causality cannot fail for a reason
unrelated to time.
