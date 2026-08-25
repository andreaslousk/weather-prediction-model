# Project state — start here

Written at the close of **session 5 (stage 4 — feature engineering, gates
still open)**, 2026-08-25, so the next session can start cold. If you read one
thing first, read [the hard downstream rule](#the-hard-downstream-rule); if you
read two, read [the no-reanalysis rule](#the-no-reanalysis-rule); if you read
three, read [what stage 4 produced](#what-stage-4-produced) — and the gate
proposal sitting unconfirmed at the end of it.

Stages 1, 2 and 3 are **complete**. Stage 4's code is complete and its two
feature tables build, but **stage 4 is NOT closed**: it stops after gate (c).
No model, no backtest, no trading logic and no real-time path exists — by
design.

**Gate (c) is RESOLVED at ≥50% and applied. (a) and (b) remain UNRESOLVED.**
That is the single most important thing to carry into the next session, along
with one further open item stage 4 surfaced —
[forecast availability at the cycle instant](#open--forecast-availability-at-the-cycle-instant).

> **Session 5 read the record here carefully first.** An earlier stage-4
> attempt (PR #6, commit `3d3c3ff`) resolved all three gates in one pass and
> was **reverted wholesale** by PR #7. Session 5 therefore built every part of
> stage 4 that does not depend on a gate answer, took **(c) alone** through a
> full gate — including an explicit reframing of its unit, challenged and
> re-evidenced before it was accepted — and stopped there. (a) and (b) were not
> evaluated at all, because both sit downstream of (c).

**Session 4 was housekeeping, not a stage.** It formalized conventions that
stages 1–3 had already converged on by repetition — PR title/body shape, the
gate-response shape, a "confirmed vs. assumed" claim-tagging convention, and a
clarification that a raw path added at a new location (never a rule-5
violation) differs from editing an existing raw file in place. Changes are in
CLAUDE.md §5, §10, §11. No code, data, or (a)/(b)/(c) touched.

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

**That rationale is true but incomplete — it covers two uses of a running max
and misses a third.** If a running max is ever used as a **truncation bound**
(zeroing buckets below what has already been observed), a stray spike zeroes the
bucket that settles — a hard, confident error rather than feature noise. Prior
measurement: a plain running max exceeded the official high on **1.1% of NYC
days, worst +4.4 °C**, from a spurious reading before a station outage. Recorded
in full, with a mitigation that worked, in
[forecast_extraction.md](forecast_extraction.md#a-caveat-that-belongs-with-the-stage-1-spike-filter).
Not built — weigh it when truncation is actually on the table.

**As of session 3, "the official CLI daily max" is no longer a forward
reference.** `data/processed/KNYC_labels.parquet` is that series — see
[what stage 3 produced](#what-stage-3-produced).

---

## The no-reanalysis rule

> **Forecast inputs are archived as-issued forecasts. Never reanalysis.**

ERA5 and every other reanalysis product is built using observations from *after*
the valid time. Training on one leaks the future: the backtest looks excellent
and the live model fails. Every row of the forecasts table is what a model
actually predicted before the outcome was known, and the build asserts
`lead_hours > 0` on every row (minimum observed lead: **+5h**).

This also rules out **Open-Meteo's Historical Forecast API** — not reanalysis,
but it stitches each valid hour from the freshest available run, so the
effective lead is ~0–24h and unrecorded. If that source is ever added, use its
Previous Runs API instead.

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

## What stage 2 produced

`data/processed/KNYC_forecasts.parquet` — archived **as-issued** NBM forecasts
for KNYC, the inputs for a model that **adjusts** an existing forecast rather
than building one from scratch.

| | |
|---|---|
| Rows | **201,445** |
| Key | `(issue_time, target_time, lead_hours, model, member)` |
| Models | `NBS` (leads 5–71h, 3-hourly), `NBE` (leads 17–359h, 12-hourly) |
| Runs | 01/07/13/19 UTC, 4,380 of 4,384 cycles per model |
| Coverage | 2023-01-01 → 2025-12-31 issue times; targets run to 2026-01-15 |
| Raw cache | `data/raw/forecast/KNYC/nbm/<model>/YYYY-MM.parquet`, 72 files |
| Units | °F throughout, unconverted — NBM ships whole-degree °F |

Full detail: [forecast_extraction.md](forecast_extraction.md).

### The day-boundary finding — read before writing any join

> **The daily window is local STANDARD time, year round. Not the IANA zone.**

NWS climate reports run midnight-to-midnight local *standard* time, so during
DST the day runs **1 AM to 1 AM local**. Using `America/New_York` instead shifts
the window an hour for ~8 months a year, which changed the observed daily max on
**36 of 960 days (3.75%), worst 8.0 °F** — wider than a 2 °F bucket. Every one
of those days falls inside EDT and none in standard time, which is the signature
the mechanism predicts.

`config.yaml` now carries `station.standard_utc_offset_hours: -5` as the thing
that defines the window, with `timezone` kept as the **validation target**:
`load_config` checks the stated offset against that zone's real January offset
and raises on mismatch. A wrong value would error nowhere and silently shift
every day boundary.

**NBM's `txn` valid at 00Z on day D+1 is local day D's maximum** (12Z carries
the overnight min). Verified by scoring shortest-lead forecasts against
observed: MAE 1.90–2.06 °F at offset 0 versus 5.44–6.06 °F at ±1 day.

What the data could *not* settle: standard time versus IANA. All four candidate
windows scored within 0.17 °F, and on the seven days where they disagree the
mean error was 4.000 °F against both, identically — forecast error swamps the
one-hour difference. That question is answered by the NWS convention, which is
why the offset is explicit config with a load-time check rather than inferred.

### The bias finding — this is the signal, not a defect

**Superseded by session 3's re-run against real CLI labels — see below.** Kept
here as the historical, provisional measurement; the numbers below are current.

35,195 forecast/observed pairs, forecast `txn` vs stage 1's observed daily max.
**Comparison only; neither dataset was corrected or reconciled.**

- **Bias is flat across lead while MAE triples**: −0.78 °F at day 1 → −0.56 °F
  at day 11, while MAE goes 1.97 → 5.53 °F. A bias that does not decay with lead
  is not forecast difficulty — it is a systematic offset, exactly what a
  bias-correction layer removes.
- **The offset flips sign seasonally**: April **−1.93 °F**, June **+0.93 °F** —
  a 2.9 °F swing. A single global intercept would be wrong in both directions
  depending on month.
- Pooled bias −0.69 °F, MAE 3.45 °F. Within ±2 °F: 51.5%.

**Caveat that matters:** measured against stage 1's 30-minute bins, **not CLI**.
Binning can only lower an observed max relative to the true peak, biasing this
comparison toward looking warm-forecast. The *structure* (flat in lead, flipping
in season) is robust; the exact magnitudes are not.

**Session 3 confirmed that caveat by measurement**: re-run against CLI labels,
pooled bias moved to −0.42 °F (less negative, as the caveat predicted) and MAE
to 3.35 °F. Full re-run in [what stage 3 produced](#what-stage-3-produced).

### No ensemble members — a known reduction

There are no members in this table. Open-Meteo's ensemble endpoint retains only
a rolling ~3-month window and GEFS reforecast v12 ends in 2019, so member-level
history for 2023–2025 exists only in operational GEFS GRIB2 (millions of
byte-range requests to subset to a point). NBM's `tsd`/`xnd` standard deviations
stand in. **They assume normality** where members would not. Revisit only if
tail calibration fails.

### 2026-05 is a hard boundary for extending the range

Measured 2026-08-14: the IEM MOS archive served 01/07/13/19Z through **2026-04**,
then **00/06/12/18Z from 2026-05** — and **NBE dropped from four cycles a day to
two (00/12Z only)**. The 2023–2025 dataset sits entirely inside the old regime
and is unaffected.

**Widening `date_range` past 2026-04 is a regime change, not a config edit.**
NBE's cadence halves, so a panel spanning the boundary holds two different
sampling rates for the same model; and every run hour shifts by one, so the
same nominal `lead_hours` means a run issued at a different time of day either
side of it. Updating `forecast.nbm.run_hours_utc` silences the run-coverage
report without fixing any of that. The options are: stop at 2026-04, model the
regimes separately, or carry an explicit regime flag. Detail in
[forecast_extraction.md](forecast_extraction.md#the-run-hours-have-since-changed--read-before-extending-the-range).

Measured at the same time: the MOS archive lags real time by **~5h**, far less
than the 1-minute archive's 18–36h. The shared `lag_days: 3` is conservative
for it, deliberately.

### Stage 2 verified behaviors

- **Idempotency** — a second run reports `cached=72` and re-hits the network
  zero times.
- **Missing runs left absent** — 4 cycles per model (0.09%), all isolated, no
  day missing all four. Nothing filled, interpolated, substituted, or carried
  forward. The list prints on every build.
- **Re-transmitted cycles collapsed** — 50 duplicate keys across two cycles;
  46 identical (lossless), 4 disagreeing by 1 °F where **the later, corrected
  bulletin is kept**. That correction may not be what was on the wire at trade
  time; immaterial at 4 rows, but it is a convention, not an accident.
- **No reanalysis** — asserted every build: zero rows with `lead_hours <= 0`,
  minimum lead +5h. Only the IEM NBM archive is fetched.
- **Stage 1 unchanged by the `http.py` extraction** — re-verified after the
  refactor: `cached=36`, 52,534 bins / 38,817 populated, raw-file hashes
  identical.

## What stage 3 produced

`data/processed/KNYC_labels.parquet` — the official NWS Daily Climate Report
(CLI) daily maximum for KNYC. **This is the label**, per the hard downstream
rule above; nothing else in this project is.

| | |
|---|---|
| Rows (days) | **1,094** |
| Key | `local_day` (local **standard**-time calendar day) |
| Coverage | requested 2023-01-01 → 2025-12-31 (1,096 days); **1,094 present (99.82%)** |
| Missing | `2025-06-02`, `2025-06-03` — absent upstream, left absent, never filled |
| Raw cache | `data/raw/label/KNYC/cli/YYYY.json`, 3 files (JSON, not parquet — see full doc) |
| `tmax_f` range | 19 .. 99 °F, inside plausibility bounds |

### Gate 0 — CLI chosen, GHCN-Daily TMAX rejected

Before any fetch: is CLI directly obtainable, and is GHCN-Daily TMAX an
acceptable proxy or a silent rule-1 violation (an earlier, abandoned branch of
this project used GHCN in place of CLI without documenting the substitution)?

**CLI is directly obtainable** via IEM's `/json/cli.py`, which parses the
actual archived `CLINYC` bulletins (WFO OKX) — verified against the raw
bulletin text on a spot check, not just trusted from the JSON.

**GHCN-Daily TMAX was rejected, not just deprioritized.** For `USW00094728`
(confirmed = Central Park), every sampled day's GHCN TMAX carries source flag
`W` — "WBAN/ASOS Summary of the Day from NCDC's Integrated Surface Data
(ISD)" — never `1` (CF6/CLI). GHCN's TMAX for this station is NCEI's own
resummarization of ISD observations, not the CLI report, under the same
variable name. Using it would have been the same mistake rule 1 bans, just
laundered through NCEI's pipeline. Full evidence and the CLI-vs-GHCN table:
[label_extraction.md](label_extraction.md#gate-0--cli-vs-ghcn-daily-resolved-before-any-fetch).

Also verified: `USW00094728` = Central Park (confirmed via NCEI station
detail); Meteostat's `72506` → `USW00014704` = Otis ANG Base, MA, not Central
Park (confirmed, correctly excluded).

### Day boundary — confirmed, not remapped

CLI's own day is defined as midnight-to-midnight **local standard time**,
identical to this project's convention — so `local_day` is CLI's `valid` field
taken as-is, no offset applied (unlike NBM's `txn`, which needed one).
Corroborated on the full 1,094-row table: bulletins are issued a median of
**1.35h** after the local-standard midnight that closes the day they report
on (p1 1.27h, p99 5.38h). 11 rows (1.0%) are timing outliers, reported not
dropped. Detail:
[label_extraction.md](label_extraction.md#day-boundary-confirmation--no-remapping-applied).

### CLI revision — corrected, this was wrong when first written down

**A follow-up session found and fixed a false claim in this document.** Gate
0 originally stated "no revision mechanism was observed" for CLI. That was
wrong: the initial build had already found one `CCA` (corrected) bulletin
in-sample, and a systematic re-check of every `product` id's shape (not just
the timing-outlier list) found **3 of 1,094 label dates (0.27%)** carry a
corrected bulletin: `2024-11-08`, `2024-11-09`, `2025-02-02`. **CLI does
revise.** The Gate 0 recommendation (CLI over GHCN) is unaffected — revision
was one of five compared axes, and GHCN still loses on the other four — but
the false claim has been corrected everywhere it was written down, not left
for a future session to inherit uncritically.

**What actually happens when it does, confirmed by fetching and diffing every
transmission (`src/wx/label/revisions.py`), not assumed:** in all 3 known
cases, the `MAXIMUM` field — what `tmax_f` comes from — is unchanged between
the original and corrected bulletin (the 2025-02-02 correction was to
snowfall, not temperature). `KNYC_labels.parquet` carries the corrected
value in every case, matching the latest transmission — the same "keep the
later, corrected bulletin" convention stage 2 uses for re-transmitted NBM
cycles, here forced by `/json/cli.py` having already resolved to one value
per day before this project's code runs, rather than chosen by this
project's own dedupe logic.

**"Latest wins" is CLOSED, not an open assumption — confirmed by reading
IEM's ingest source, not inferred from 3 cases matching by luck.** IEM's CLI
product ingest (`pyIEM`'s `nws/products/cli.py::sql_data`, called on every
ingested CLI product) only overwrites the stored row for a `(station, valid)`
when the new transmission's product id sorts chronologically later; an
out-of-order transmission is silently rejected. That is a monotonic guarantee
by construction, and it generalizes to any number of successive corrections,
not just the single-correction case seen here. Full citation and quoted
source in
[label_extraction.md](label_extraction.md#derived-table--the-convention-stated-explicitly).
Also checked live, every run: `validate.report_revisions` now compares the
actual built `tmax_f` against the latest archived transmission for every
flagged date and would flag a mismatch loudly — a tripwire in case this
guarantee ever stops holding, not dependent on anyone re-reading source to
notice.

**Raw layer:** the main raw cache never held the superseded transmission for
these 3 dates (a completeness gap, not a rule-5 violation — nothing was ever
edited in place, `/json/cli.py` simply never exposed the earlier version to
begin with). That gap is now closed: `revisions.py` fetches every
transmission of a flagged bulletin from IEM's separate AFOS text archive and
caches all of them, immutably, under
`data/raw/label/KNYC/cli/revisions/<local_day>.json`. It runs automatically
on every `build_labels.py` call, only for flagged dates, idempotently.

**Open thread, staying open — this one is NOT closed:** 3 cases in 1,094
days does not establish a rate or prove temperature is never touched by a
correction — it only describes the 3 cases actually observed. (The
*resolution mechanism* is settled; whether a correction ever changes
temperature specifically is not, and can't be from 3 samples.) If a future
session widens the date range, adds a station, or simply rebuilds after more
days accumulate, watch `scripts/build_labels.py`'s `REVISIONS` report for new
`-CCA` dates and its tripwire line for each. Not chased further than that
here; no general policy is needed until the label-unchanged pattern actually
breaks.

### The bias re-run — real ground truth, for the first time

Stage 2's bias comparison was flagged provisional pending CLI. Re-run against
1,094 real labels (56,591 forecast/label pairs):

| | Was (stage 1 bins) | Now (CLI) |
|---|---|---|
| Pooled bias | −0.69 °F | **−0.42 °F** |
| Pooled MAE | 3.45 °F | **3.35 °F** |
| April bias | −1.93 °F | **−1.01 °F** |
| June bias | +0.93 °F | **+1.44 °F** |

The pooled bias moved less-negative exactly as stage 2's binning caveat
predicted (binning can only lower an observed max, biasing the old comparison
warm). The flat-bias/tripling-MAE lead-time structure held, sharper than
before. The seasonal sign flip persisted — but its magnitude moved in
*opposite* directions per month (April shrank, June grew), which the binning
caveat alone does not explain. Not investigated further this session; worth a
look whenever seasonal bias correction is actually designed. Full tables:
[label_extraction.md](label_extraction.md#the-bias-re-run--against-real-ground-truth-for-the-first-time).

### Stage 3 verified behaviors

- **Idempotency** — a second run reports `fetched=0 refreshed=0 cached=3
  failed=0`, zero network calls.
- **No fabrication** — the 2 missing 2025 days are absent in output; the
  build raises rather than silently deduping if a duplicate `local_day` ever
  appears (none did, across the full table, confirming Gate 0's spot check).
- **Config-driven** — `label.cli.station_id` is explicit config, never
  derived from `station.id`, same convention as `forecast.nbm.station_id`.

Full detail: [label_extraction.md](label_extraction.md).

## What stage 4 produced

Two causal feature tables over stages 1–3, both predicting **the same
quantity**: local-standard day D's official CLI daily maximum. CLAUDE.md rule 1
— the running observed max is a feature in both, never a target and never a
truncation bound. Full detail:
[feature_engineering.md](feature_engineering.md).

| | day-before | day-of |
|---|---|---|
| Runs during | local-standard day **D−1** | local-standard day **D** |
| Update trigger | **event-driven** — a stage-1 bin closes, or an NBM run is issued | **hourly clock** from local-standard midnight |
| Rows delivered | **37,434** × 50 | **21,539** × 51 |
| Mean per-row coverage (pre-cut) | 86.0% | 73.9% |

`data/processed/KNYC_features_{day_before,day_of}.parquet`. The build fetches
nothing — it replays the processed layer, so it is `--no-fetch` by
construction.

### The causality boundary — one implementation

`src/wx/features/availability.py`. Two boundaries, and conflating them is the
classic leak:

- **A stage-1 bin is not readable until it has closed.** The bin stamped 14:00
  covers `[14:00, 14:30)`, so a row whose cutoff is 14:00 may read bins stamped
  up to **13:30**. `features.observation_lag_bins` cannot be set below 1 —
  a lag of 0 leaks half an hour of the future into every row and still produces
  a table that looks entirely plausible.
- **Forecasts are filtered on `issue_time`, never `target_time`.** A forecast's
  target is by construction in the future of its issue, which is exactly why
  filtering on the wrong one hands the model the answer.

Archive lag is deliberately **not** modelled: an observation exists once its
bin closes and a forecast exists once its cycle is issued. These are training
sources with no real-time path (rule 10), so there is no live feed whose
latency the cutoffs would have to match.

### Structural finding — NBM's daily max stops refreshing at 2 AM

**Verified this session.** NBS's `txn` maximum for local day D is available
only at leads 17, 23, 29 … 71h, so the last run carrying one is **07Z on D —
2:00 AM local standard time**. Every day-of cutoff after that holds a *frozen*
daily-max forecast, 21h stale by late evening (median age at cutoff 10.0h).
NBE does not help: it also starts at lead 17h.

The day-of model would therefore have had no forecast input that updates during
the day. The fix uses the same product and the same stage-2 columns — no new
source, no union: **`fcst_tmp_rest_max_f`**, the max forecast `tmp` over the
part of day D still ahead of the cutoff, from the freshest run available then.
Median run age 4.0h against `txn`'s 10.0h. It is a different quantity from
`txn` (a max of 3-hourly point forecasts under-samples a true daily max), so it
is carried *alongside*, not instead.

`features.forecast_model: NBS` alone, per rule 8: NBE begins at lead 17h and so
would be structurally absent on every day-of cutoff after mid-morning. NBE
stays an **anticipated widening** for a longer-horizon model, not a rejection.

### Verified this session

- **Causality asserted every build**, and additionally hand-checked: for the
  day-of row of 2024-07-18 at 2:00 PM local standard, 28 bins are visible,
  their hand-computed max is 86.0 °F, the table says 86.0 °F, and the first
  hidden bin (85.0 °F) is not incorporated.
- **Handoff**: all 1,093 hour-0 day-of rows carry `day_bins_so_far == 0` and a
  null running max — they know nothing of their own day.
- **Monotone information**: the day-of running max decreases within a day on
  **0 of 1,094 days**.
- **Label provenance**: `tmax_f` equals the CLI label on 100% of rows in both
  tables; the build fails if the label column is ever *identical* to
  `day_tmpf_max_so_far`, `obs_tmpf_max_24h` or `fcst_txn_f`.
- **Stages 1–3 unchanged**: all three rebuild from cache to identical counts
  (52,534 bins / 201,445 forecast rows / 1,094 labels) after the `features:`
  config block was appended.

### The truncation-bound caveat, re-measured — this corrects a number above

[The hard downstream rule](#the-hard-downstream-rule) cites a prior measurement
that a plain running max exceeded the official high on **1.1% of days, worst
+4.4 °C**. Re-measured on this project's own series (780 well-formed days):

- The running max exceeds the label on **31.4%** of days — far more often.
- But **232 of the 245 exceedances are exactly +1 °F**: stage 1's `tmpf_max`
  is a max of 1-minute readings and CLI is a whole-degree official value, so a
  systematic +1 °F offset is the normal case, not a defect.
- The hazardous tail matches the prior figure closely: **≥2 °F on 1.67%**,
  **≥4 °F on 0.38%**, worst **+19 °F**.

Conclusion unchanged and reinforced. Nothing was built toward truncation.

### Gate (c) — RESOLVED at ≥50%, confirmed and applied

`features.min_window_coverage_frac: 0.50`. The cut is applied by default;
`--no-coverage-cut` rebuilds unfiltered to audit what it removed.

> **Coverage is the share of the trailing 24 hours of bins a row may see that
> carry a temperature** — 48 bins, identical for both regimes, strictly
> backward-looking. Minimum **≥ 50%**.

**The unit was reframed from per-calendar-day to per-row, explicitly and with
confirmation.** STATE.md originally wrote (c) as a per-day threshold, which
assumed one training example per day; the two-regime shape gives ~36 + 24 rows
per day with different information sets. Decisive reason: **a per-day rule is
not implementable causally for the day-of regime** — filtering a 9 AM row on
how covered the day *turned out* selects training rows on post-cutoff
information, so the model would be trained on a population it cannot identify
at prediction time. Full argument and the two secondary reasons:
[feature_engineering.md](feature_engineering.md#gate-c--minimum-per-row-coverage--resolved-at-50).

**Why 50% and not higher.** Below it, `prev_day_tmpf_max` is null on 18–35% of
rows; just above it, 2.1%, and the curve is flat thereafter. The day-level
translation is what settled it against ≥65%: that would cost **21% of the days
that keep most of their clock** (854 → 672) and fragment 2023 badly (whole
retained days 218 → 117) for no measurable gain.

| threshold | day-of ≥1 row | day-of ≥18 of 24 rows | both regimes, decisive hours |
|---|---|---|---|
| no cut | 1,094 | 1,094 | 1,093 |
| **≥ 50%** | **967** (282/341/344) | **854** (231/308/315) | **867** (235/315/317) |
| ≥ 65% | 910 (246/328/336) | 672 (143/262/267) | 686 (146/272/268) |
| ≥ 75% | 901 (243/326/332) | 626 (130/249/247) | 633 (132/254/247) |

**The cut is hour-neutral** — `verified-this-session`. Day-of retention at ≥50%
is flat across all 24 hours; afternoon-minus-overnight skew is −0.6% (2023),
+0.9% (2024), −0.1% (2025), so it does not strip the hours in which the daily
maximum occurs. This extends the raw-bin uniformity finding to the derived rule.

**Rejected:** stage 2's ≥40/48 report cut, on its own terms (rule 12), not by
resemblance; ≥65% and above; and no cut at all, which would keep 3,096 day-of
rows whose trailing window is literally empty.

**Bearing on (a):** "keep 2023" no longer means keeping 365 whole days — it
means keeping hours from partially-retained days, so (a) must be argued on both
a row count and a day count, and they do not move together.

### Two defects the post-cut sample review found — both fixed

Found by inspecting real rows, invisible in every summary table.

- **Forecast triggers were inert and duplicated rows.** A cycle time is a whole
  hour and bins close on the hour and half hour, so 3,062 of 3,581
  forecast-trigger rows (85.5%) were byte-identical duplicates of an
  observation row at the same instant, double-weighting it. Coincident rows are
  now collapsed, `trigger` recording both events.
- **The running max vanished whenever the last visible bin was empty.**
  `cummax` returns NaN at NaN positions, so `day_tmpf_max_so_far` was null on
  **11.1% of day-of rows** — the single most important feature for that regime
  — while `day_bins_so_far` correctly reported bins seen. Fixed by carrying it
  forward within the day. Not rule-7 filling: an empty bin contributes nothing
  to a max, so the max is unchanged rather than unknown.

### OPEN — forecast availability at the cycle instant

**New, unresolved, and it blocks the day-before model's trigger meaning what it
says.** The archive records each run's **cycle** time, not its transmission
time. With a strict `issue_time < cutoff` test, a row cutting off exactly at a
cycle instant cannot see that cycle — which is why forecast triggers are inert
(median forecast age on them: 6.0h, i.e. the *previous* run). Options: treat
the cycle time as the availability time (optimistic); set a positive
`min_forecast_age_hours` (any value is invented — rule 6); or drop the forecast
trigger (contradicts the stated model shape). Until settled, the day-before
regime effectively updates on observations alone.

### A pointer for gate (b), carried in UNVERIFIED

The reverted stage-4 attempt (`3d3c3ff`) claimed NCEI ISD holds only hourly
METARs for KNYC in 2023-11 (median 60-minute cadence), which would defeat the
"higher-resolution archive" premise behind (b). **That claim was not
re-verified this session** and comes from reverted work — treat it as a lead to
check, not a finding. (b) requires establishing what ISD actually has before
any proposal is made.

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
- **Session 3 note, not a resolution:** labels now exist for 99.82% of days
  regardless of how this lands — 2023 has a CLI label for all 365 days either
  way. This is about **feature-side** coverage, so it doesn't answer (a); it
  does mean the case for keeping 2023 no longer has to also justify label
  availability, only feature quality.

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
- **Stage 2 did not answer this.** Its validation report uses a ≥40-of-48-bin
  cut to decide which days are trustworthy enough to compare a forecast
  against. That is an **analysis convenience for one report**, not a project
  threshold. Do not promote it to (c) because it happened to be used there —
  (c) has to be decided on its own terms against the model actually chosen.

## Scope boundary

Sessions 1, 2 and 3 were data extraction only, and stayed there. Session 5
added stage 4's feature layer and stopped at gate (c). Not built, deliberately:
the coverage cut itself, model, backtest, trading logic, live/real-time feed.

All three archives are **training sources only**. The IEM 1-minute archive
lags 18–36h; the NBM archive is likewise historical; the CLI archive is
same-night but still a historical pull, not a live feed. None can serve a
real-time path, so do not wire one to them. A live path needs the current NBM
bulletin feed and a live CLI feed, both different endpoints, neither built.

## Rebuilding

```bash
python scripts/build_dataset.py              # stage 1: 30-min observed series
python scripts/build_dataset.py --no-fetch   # rebuild from cache, no network
python scripts/build_dataset.py --force      # re-download every month

python scripts/build_forecasts.py            # stage 2: as-issued forecasts
python scripts/build_forecasts.py --no-fetch # rebuild from cache, no network
python scripts/build_forecasts.py --force    # re-download every month

python scripts/build_labels.py               # stage 3: CLI daily-max labels
python scripts/build_labels.py --no-fetch    # rebuild from cache, no network
python scripts/build_labels.py --force       # re-download every year
```

Uses the `machine_learning` conda env (pandas 3.0.2, requests, pyarrow, PyYAML,
matplotlib).

**The raw layer under `data/raw/` is immutable.** QC and resampling parameters
can be changed in [config.yaml](../config.yaml) and replayed with `--no-fetch`
at no cost to the service and no loss of history. Never edit files in
`data/raw/` in place.

That applies to the forecast raw layer too, and it is how the **anticipated
widening** gets paid for: the derived forecasts table carries only the 10-field
NBS/NBE intersection, but sky cover, wind and precipitation are sitting in raw,
unfetched-again, one `--no-fetch` replay away. They were left out to avoid
structurally-null columns in a union table, **not** because they were judged
unnecessary — clear-and-calm versus overcast-and-windy is a strong signal for a
daily maximum and a feature session will likely want them back.
