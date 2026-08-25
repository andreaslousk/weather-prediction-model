# Project state — start here

Written at the close of **session 4 (housekeeping — CLAUDE.md conventions)**,
2026-08-24, so the next session can start cold. If you read one thing first,
read [the hard downstream rule](#the-hard-downstream-rule); if you read two,
read [the no-reanalysis rule](#the-no-reanalysis-rule); if you read three,
read [what stage 3 produced](#what-stage-3-produced) — the label series the
hard downstream rule pointed at now actually exists.

Stages 1, 2 and 3 are **complete**. No modeling, no features, no trading
logic, and no real-time path exists yet — by design, not omission.

**Session 4 was housekeeping, not a stage.** It formalized conventions that
stages 1–3 had already converged on by repetition — PR title/body shape, the
gate-response shape, a "confirmed vs. assumed" claim-tagging convention, and a
clarification that a raw path added at a new location (never a rule-5
violation) differs from editing an existing raw file in place. Changes are in
CLAUDE.md §5, §10, §11. No code, data, or (a)/(b)/(c) touched.

**The three open decisions (a), (b) and (c) remain UNRESOLVED.** Sessions 2
and 3 did not touch them and deliberately did not resolve any of them in
passing. Session 3 did surface one fact that bears on how (a) should
eventually be weighed — see
[label_extraction.md's note on the open decisions](label_extraction.md#bearing-on-the-open-decisions--still-unresolved)
— but the decision itself is untouched.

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
