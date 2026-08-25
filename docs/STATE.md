# Project state — start here

Written at the close of **session 5 (stage 4 — feature engineering)**,
2026-08-24, so the next session can start cold. If you read one thing first,
read [the hard downstream rule](#the-hard-downstream-rule); if you read two,
read [the no-reanalysis rule](#the-no-reanalysis-rule); if you read three,
read [what stage 4 produced](#what-stage-4-produced) — the two causal feature
tables the modelling session will train on, with
[what stage 4 found](#what-stage-4-found) alongside it.

Stages 1, 2, 3 and 4 are **complete**. No model, no backtest, no trading logic
and no real-time path exists yet — by design, not omission.

**The three open decisions (a), (b) and (c) are now RESOLVED**, at the gates in
session 5, in the order (c) → (a) → (b) that STATE.md required. Outcomes and the
evidence behind each are in
[gate outcomes](#gate-outcomes--a-b-and-c-resolved-in-session-5). What replaced
them as open items is listed in
[what is still open](#what-is-still-open-after-stage-4) — those are modelling
decisions, not data decisions, and they are genuinely undecided.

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
  not bias the daily peak**. This was the key fact for decision (a), which
  [session 5 resolved](#a--resolved-keep-2023-coverage-flag-only-no-sample-weighting)
  in favour of keeping 2023.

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

Two **causal feature tables**, one per model, built from stages 1–3's outputs
and nothing else. This stage touches no network and no raw file; every run is a
replay. Full detail: [feature_engineering.md](feature_engineering.md).

| | day-before | day-of |
|---|---|---|
| Cutoff | local standard midnight opening day D (D 05:00Z) | 12:00 local standard time on day D (D 17:00Z) |
| Observed features | day D−1 and earlier only | D−1 and earlier, **plus** day D up to the cutoff |
| Forecast features | runs issued < D 05:00Z | runs issued < D 17:00Z |
| Rows × columns | 1,096 × 74 | 1,096 × 84 |
| Trainable rows (coverage + a CLI label) | **900** | **828** |
| Output | `data/processed/KNYC_features_day_before.parquet` | `data/processed/KNYC_features_day_of_12lst.parquet` |

### Two tables, deliberately not one table with a model column

The day-of table's ten extra columns are exactly the `today_*` block, and the
day-before table has no column the day-of table lacks.

A shared schema would fill the day-before table with structurally-null `today_*`
columns, where "cannot causally have this" is indistinguishable from "missing" —
rule 8 applied across tables rather than across sources. Building one table and
splitting it later would be worse: a column computed under the looser cutoff
leaks into the stricter model silently.

### The label

`tmpf_max` is used throughout as an **input** (`lag1_tmax`, `today_tmax`) and
never as a target. The label is `tmax_f` from the CLI table, with no fallback
path anywhere in the stage.

### Stage 2's table was widened, as stage 2 anticipated

`wx.forecast.build.VALUE_COLUMNS` now also carries `sky`, `wsp`, `wdr`, `gst`,
`sol`, `p12`, `q12`. All 72 cached raw months carry all seven for **both** NBS
and NBE, so the intersection property holds; `vis`, `cig`, `p06` and `t03` stay
excluded as NBS-only. Done as a `--no-fetch` replay: no network, no raw file
touched, 201,445 rows before and after, **every pre-existing column
byte-identical**.

### Stage 4 verified behaviors

- **Causality asserted, not printed** — `validate.py` raises `CausalityError`,
  and checks against the *source* tables so a build bug cannot vouch for itself.
  Every observed column equals a recomputation filtered on `< cutoff`; the
  filter changes nothing for the day-before model (proving D−1 closes before the
  cutoff) and changes 680 days for the day-of model (proving the intraday cutoff
  actually bites).
- **The target is not knowable at prediction time** — day D's own CLI bulletin
  post-dates the cutoff by ≥15.53h (day-before) and ≥3.53h (day-of) on every row.
- **Leak canary** — no feature correlates above 0.995 with the target except
  `prev1_label_tmax_f` on its 2 day-before rows, where any two points correlate
  perfectly. Verified directly: that column matches day D−1's CLI maximum on
  1,089 of 1,089 day-of rows, and correlates with day D's CLI maximum at 0.911 —
  the correlation between two consecutive days' labels, i.e. ordinary
  persistence, not a leak.
- **Idempotent** — rebuilding produces byte-identical parquet.
- **No fabrication** — 34 of 74 and 44 of 84 columns carry nulls; nothing filled.

## What stage 4 found

Three findings, none of them anticipated when the stage was scoped. Each one
changed how the tables are built.

### NBM does not refresh the daily maximum intraday — read before changing the cutoff

**The freshest `txn` maximum available for local day D is always the 07Z run at
+17h lead, no matter how late the cutoff. A day-of model therefore gains nothing
over a day-before model on `txn`.**

The evidence: NBM emits a `txn` maximum for day D only from the (D−1) 13Z and
19Z runs and the D 01Z and 07Z runs. The 13Z and 19Z runs *on* day D carry no
txn-max for the day already underway — their nearest is D+1, at leads 35h and
29h.

What the day-of model gains instead is the hourly `tmp` series, which the D 13Z
run refreshes at 13/16/19 LST, across the afternoon peak.

Consequence for the build: `src/wx/features/forecast.py` selects **twice** — the
freshest run carrying a txn-max, and the freshest run overall for the hourly
fields. Selecting once would hand the day-of model a stale forecast and hide
that it was stale. `fc_txn_lead_hours_*` is emitted so the staleness stays
visible in the table.

### The same pattern governs the period aggregates

**`p12` and `q12` are read from the txn-max row, not from the hourly peak
block.**

The evidence: they describe the twelve hours *ending* at their valid time, so a
13Z run cannot supply a period that began at 12Z. Taken from the hourly block
they produced a 99.9%-null column; on the txn-max row they are 100% populated.

### Yesterday's CLI label does not exist at the day-before cutoff

**`prev1_label_tmax_f` is 99.8% null in the day-before table. That is the
finding, not a defect — do not "fix" it.**

The evidence: the CLI bulletin for day D−1 is transmitted *after* the local
standard midnight that closes it, which is after the day-before model's cutoff
and before the day-of model's. Measured against each bulletin's real
`issue_time_utc` rather than trusted from the timing distribution, the previous
day's label is in hand on **2 of 1,096 day-before rows (0.2%)** and **1,090 of
1,096 day-of rows (99.5%)**.

## Gate outcomes — (a), (b) and (c), resolved in session 5

Taken in the order (c) → (a) → (b), each with evidence printed and confirmation
taken before proceeding. Full evidence:
[feature_engineering.md](feature_engineering.md#gate-outcomes).

### (c) — RESOLVED: minimum coverage is **≥ 50% of the model's own window**

**Decision.** A day is usable when at least half the bins in that model's own
causal observed window carry a temperature — 48 bins for day D−1 in the
day-before model, 24 bins for day D before noon in the day-of model. Expressing
the threshold as a fraction of each model's own window is what makes
`coverage_frac` mean the same thing in both tables.

**The build drops nothing on it.** `coverage_frac` / `coverage_n_bins` /
`coverage_ok` are emitted on every row, and the filter is applied at training
time from `features.min_coverage_frac`. Changing the threshold needs no rebuild.

**Why 50% — it sits at a measured knee.** Take the observed daily maximum
computed from stage 1's 30-minute bins, score it against the CLI label for the
same day, and bucket by how many bins that day actually had. The error of that
raw input series against the label collapses as bin count rises and then
flattens: **6.92 °F MAE** for days with 9–16 populated bins, **2.16 °F** for
17–24, **1.37 °F** for 25–32, roughly flat above that. All three are the error
of a feature series against the label — no model is involved.

**Rejected — stage 2's ≥40/48 cut.** STATE.md warned against promoting an
analysis convenience into the project's answer, and on the merits it costs 2023
a further 95 days in order to improve what is only a *secondary* input.

**Rejected — an afternoon-only threshold.** Afternoon and whole-day coverage
disagree on ~120 days, and afternoon-only fails outright on the days that matter
most: 2023-01-26 had all 20 peak bins populated, yet its observed maximum from
those bins was 45 °F against a CLI label of 57 °F, because the true peak fell in
the unobserved 00:00–07:00 LST window. 12.5% of maxima occur before 10 LST.

### (a) — RESOLVED: **keep 2023, coverage flag only, no sample weighting**

**Decision.** Keep 2023 in both tables. The mechanism is the `coverage_frac`
feature from (c) — nothing else.

**Why — 2023 is a thinner year, not a different one.** Score NBM's raw `txn`
maximum (07Z run at +17h, the freshest available per the finding above) against
the CLI label, year by year, and the three years are statistically
indistinguishable: bias **−0.43 / −0.35 / −0.42 °F** and MAE **1.82 / 1.86 /
1.85 °F** for 2023 / 2024 / 2025, at sd 2.42 / 2.34 / 2.49. These are the error
of an unmodified forecast field against the label, not a model's output.
Seasonal pattern and label distributions are comparable across the three years
as well.

**Decisive.** The forecast side is 100% available on all 1,096 days at every
cutoff tested, so 2023's gaps cost only the secondary observed input while the
dominant NBM input is untouched. Keeping it adds 253 day-before rows — 28% of
the sample — plus a third year of seasonal variation.

**Rejected — narrowing to 2024–2025.** It gives up those 253 rows and a full
year of seasonal range to improve observed-side coverage only, on an input the
year-by-year error above shows is not where the signal is at risk.

**Rejected — sample weighting.** A second free parameter, tuned before the model
it serves exists.

### (b) — RESOLVED: **do not backfill 2023-11**

**Decision.** Leave 2023-11 absent and reported.

**Why — the premise this decision rested on is false for this station-month.**
NCEI ISD `72505394728` (confirmed Central Park, call sign KNYC) has all 30 days
of 2023-11, but as **hourly METARs**: 719 FM-15 + 62 FM-16 in 812 rows, median
inter-observation gap **60 minutes**, ~25 obs/day. That is the coarser METAR
content STATE.md said should not be the source, reached through a different door
rather than avoided.

**Moot regardless.** `resample.min_obs_per_bin` is 5, so an hourly stream yields
1 observation per 30-minute bin and **zero populated bins**. The backfill cannot
reach the derived table at all without weakening that QC rule for one month —
and those 30 days already fail (c) with zero bins.

**Rejected — backfilling with a lowered `min_obs_per_bin`.** It mixes provider
and cadence, so `tmpf_max` and `n_obs` would mean different things in that month
than everywhere else: the rule-8 union problem inside a single column.

**Rejected — degrading the whole series to hourly** to make the two providers
commensurable.

## What is still open after stage 4

These replace (a)/(b)/(c) as the project's open items. They are **modelling**
decisions and cannot be settled from the data alone — do not resolve them in
passing.

1. **How `coverage_ok` gets used.** It is emitted, not applied. Whether training
   filters on it, weights by `coverage_frac`, or feeds it as a plain feature is
   undecided, and (a)'s "no sample weighting" was a decision about *this stage*,
   not a ban on ever weighting.
2. **Whether 12 LST is the right day-of cutoff for the chosen model.** It was
   confirmed against single-feature diagnostics — candidate raw features scored
   directly against the CLI label, which is the best evidence available before a
   model exists but is not a model's error. A second cutoff is one config change
   and one rebuild; the table name carries its cutoff, so tables cannot
   overwrite each other.
3. **Whether both models are worth carrying.** The day-of table has 828
   trainable rows to the day-before's 900 and a materially better information
   set. Whether that justifies two models or one is a modelling call.
4. **Ensemble members remain absent** (stage 2). `fc_txn_spread_models` is a
   two-point disagreement, not a distribution, and `tsd`/`xnd` still assume
   normality. Revisit only if tail calibration fails.
5. **The seasonal-bias magnitudes** that moved in opposite directions between
   the stage 2 and stage 3 bias runs (April shrank, June grew) are still
   unexplained. Worth a look when seasonal bias correction is designed.

## Scope boundary

Sessions 1, 2 and 3 were data extraction only, and stayed there. Not built,
deliberately: features, model, backtest, trading logic, live/real-time feed.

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
