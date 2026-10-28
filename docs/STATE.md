# Project state — start here

Written at the close of **session 9 (chore — documentation + environment files; no code, model, data or config change)**, 2026-10-27, so the next session can start cold. If you
read one thing first, read
[the hard downstream rule](#the-hard-downstream-rule); if you read two, read
[the no-reanalysis rule](#the-no-reanalysis-rule); if you read three, read
[what stage 5 produced](#what-stage-5-produced).

Stages 1, 2, 3, 4, 4b, 5 and 6 are **complete**. Two models exist (today,
tomorrow), both converged and evaluated once against test; no backtest, no
trading logic and no real-time path exists — by design, not omission.

**All three open decisions — (a), (b) and (c) — are now RESOLVED**, each at its
own gate, in that dependency order, each against the model actually built. They
are recorded with their evidence below and are no longer open questions. The
forecast-availability question stage 4 surfaced is also **closed** — see
[the forecast availability rule](#the-forecast-availability-rule--the-cycle-time-ambiguity-closed).

What is still open is listed in
[Open threads](#open-threads--carried-forward-not-acted-on): three named
uncertainties, none of which blocks modeling.

> **Session 5 read the record here carefully first.** An earlier stage-4
> attempt (PR #6, commit `3d3c3ff`) resolved all three gates in one pass and
> was **reverted wholesale** by PR #7. Session 5 therefore built every part of
> stage 4 that does not depend on a gate answer, then took **(c) and (a)
> through separate gates in that order**, each with evidence, each stopping for
> confirmation — (c)'s unit reframing was challenged and re-evidenced before it
> was accepted. (b) is left open rather than folded in.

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

**One causal feature table** over stages 1–3: one row per local-standard hour,
carrying two training targets. Full detail:
[feature_engineering.md](feature_engineering.md).

`data/processed/KNYC_features_hourly.parquet` — **21,539 rows × 68 columns**,
from 26,304 hourly cutoffs. The build fetches nothing; it replays the processed
layer, so it is `--no-fetch` by construction. (Was 21,563 as first delivered;
stage 4b dropped 24 rows that carry no label on either target — see
[what stage 4b produced](#what-stage-4b-produced).)

| Column | Meaning |
|---|---|
| `tmax_f_today` | official CLI maximum for the row's **own** local day |
| `tmax_f_tomorrow` | official CLI maximum for the **next** local day |

Both come only from stage 3's CLI table (rule 1). The running observed max is a
**feature** in both framings — never a target, never a truncation bound. 21,491
rows are usable for both targets; 24 for `today` only and 24 for `tomorrow`
only (a row missing one label is kept — it remains a valid example for the
other; a row missing **both** is dropped).

**No row is filtered by hour.** An early-morning row is a legitimate input for
both targets. The only cut applied is decision (c)'s coverage cut.

### This replaced a two-table design, on evidence

Stage 4 first built two tables — a day-before table (event-driven rows during
D−1) and a day-of table (hourly rows during D). The single table is **not a
merge of those**; it is one feature definition evaluated hourly, which works
because the features a row may causally see do not depend on which day is being
predicted. That removes the rule-8 question entirely: one feature set reused,
not two column sets stitched together.

- **The event-driven cadence bought redundancy, not signal** — ~36 rows a day
  against a fixed clock's 24, covering essentially the same days (966 vs 962
  target days). It also self-selected onto well-covered periods, since a row
  could only exist where an observation had arrived.
- **Forecast triggers were inert.** Under a strict `issue_time < cutoff` test,
  no forecast-triggered row could see the run that triggered it, and 3,062 of
  3,581 (85.5%) were byte-identical duplicates of an observation row.

### The forecast availability rule — the cycle-time ambiguity, closed

> **A run counts as available only once a later NBM cycle has already fired.**

The archive records each run's **cycle** time, not its transmission time.
Testing `issue_time < cutoff` hands a row a bulletin not yet sent; inventing a
lag fabricates precision the source does not give (rule 6). *"A later cycle has
fired"* needs neither — it is read off the archive's own cycle sequence, so a
missing cycle correctly defers availability to the next one that exists.

**Measured cost:** `txn` MAE 1.96 → 2.03 °F on the `tomorrow` framing
(**+0.067**) and 1.82 → 1.82 on `today` (**−0.002**), against a ~2 °F baseline.
Effectively free.

### Structural finding — the daily max freezes at 2 AM

NBS's `txn` for local day D is available only at leads 17–71h, so the last run
carrying one is **07Z on D — 2:00 AM local standard**. Every later cutoff on D
holds a frozen daily-max forecast. Addressed with
`fcst_{target}_tmp_rest_max_f` — the max forecast `tmp` over the part of the
target day still ahead — from the same product and the same stage-2 columns.
NBE does not help: it also starts at lead 17h, and carrying it would leave
structurally absent columns after mid-morning (rule 8). NBE stays an
**anticipated widening**.

### Causality — verified per target, independently

Asserted on every build against each target's own day, not inferred from the
other:

| | `today` | `tomorrow` |
|---|---|---|
| Cutoff before the target day ends | all rows | all rows |
| Cutoff sits … before that day ends | 1–24h | 25–48h |
| Rows that can read **any** observation of the target day | 20,684 | **0** |

The `tomorrow` target is strictly blind to its own day — the largest
`obs_visible_through − tomorrow's midnight` in the table is **−1.5h**.

**Brute-force re-verified** against stage 1 on 1,500 random rows, recomputing
features from the raw series without using this stage's code: **0 mismatches**
on `obs_tmpf_max_24h`, `obs_bins_24h` and `day_tmpf_max_so_far`; 0 rows reading
at or after their own cutoff. Both label columns match CLI on every row.

### Three defects found by inspecting real rows — all fixed

Each was invisible in every summary table; each is now a build-time assertion.

1. **Trailing windows could belong to another instant.** Stage 1 omits absent
   bins, so a row whose boundary fell in a gap was `merge_asof`-matched to the
   last bin that existed and inherited *its* trailing-window summary. A row at
   8 PM on 2025-12-31 reported `obs_bins_24h = 42` when its true trailing 24h
   held **zero** — and that number is the numerator of `obs_coverage_24h`,
   **what decision (c) filters on**. Fixed by reindexing to a complete
   30-minute grid; the build now asserts every boundary matches its own grid
   position.
2. **The running max vanished whenever the last visible bin was empty** —
   `cummax` returns NaN at NaN positions — hitting **11.1% of day-of rows**.
   Carried forward within the day now. Not rule-7 filling: an empty bin
   contributes nothing to a max. Same cause nulled `obs_tmpf_trend_*` on 14.5%.
3. **Forecast triggers inert and duplicating rows** (superseded design),
   resolved at the source by the fixed hourly clock plus the availability rule.

### The truncation-bound caveat, re-measured — corrects a number above

[The hard downstream rule](#the-hard-downstream-rule) cites **1.1% of days,
worst +4.4 °C**. Re-measured on 780 well-formed days: the running max exceeds
the label on **31.4%** of days, but **232 of 245 exceedances are exactly
+1 °F** (a 1-minute max against a whole-degree official value). The hazardous
tail matches the prior figure: **≥2 °F on 1.67%**, **≥4 °F on 0.38%**, worst
**+19 °F**. Conclusion unchanged and reinforced; nothing was built toward
truncation.

### Gate (c) — RESOLVED at ≥50%, confirmed and applied

`features.min_window_coverage_frac: 0.50`. Applied by default;
`--no-coverage-cut` rebuilds unfiltered.

> Coverage is **the share of the trailing 24 hours of bins a row may see that
> carry a temperature** — 48 bins, strictly backward-looking. Minimum **≥50%**.

**The unit was reframed from per-calendar-day to per-row, explicitly and with
confirmation.** STATE.md originally wrote (c) as a per-day threshold, which
assumed one training example per day. Decisive reason: **a per-day rule is not
implementable causally** — filtering a 9 AM row on how covered the day *turned
out* selects training rows on post-cutoff information, so the model would be
trained on a population it cannot identify at prediction time.

**Why 50% and not higher.** Below it, `prev_day_tmpf_max` is null on 13–22% of
rows; just above it, 2.4%, and flat thereafter. The day-level translation
settled it against ≥65%, which costs **21% of the days that keep most of their
clock** (854 → 672) and fragments 2023 (whole retained days 218 → 117) for no
measurable gain.

| threshold | ≥1 row | ≥18 of 24 rows | both framings, decisive hours |
|---|---|---|---|
| no cut | 1,094 | 1,094 | 1,093 |
| **≥ 50%** | **967** | **854** | **874** (237/316/321) |
| ≥ 65% | 910 | 672 | 686 |

**Target-independent by construction** — coverage does not depend on which day
is predicted — and re-verified per target every build: retention skew
(10 AM–4 PM minus midnight–5 AM) is **+0.0%** for both, and both lose the same
127 target days. `verified-this-session`.

**Rejected:** stage 2's ≥40/48 report cut, on its own terms (rule 12);
≥65% and above; and no cut at all, which would keep ~3,100 rows whose trailing
window is literally empty.

**Bearing on (a):** "keep 2023" no longer means keeping 365 whole days — it
means keeping hours from partially-retained days, so (a) must be argued on both
a row count and a day count, and they do not move together.

### (a) RESOLVED — keep 2023, coverage as a feature, no sample weighting

**Confirmed at the gate, session 5**, against the model actually built and the
≥50% cut confirmed in (c) — not against the hour-uniformity fact alone, which
this document had warned was insufficient to land either way.

- 2023 contributes **27.9% of rows / 29.2% of days** (21,515 / 966 keeping it,
  against 15,516 / 684 narrowing).
- **Every month gains days under KEEP and none loses** — 60–90 per month
  against a narrowed 50–61.
- **Retained 2023 rows measure nearly as good as 2024/25** once (c)'s cut has
  run: mean coverage 0.84 vs 0.92/0.87, and its *median* (0.94) beats 2025's
  (0.85); prev-day-max null 0.93% vs 0.81%/0.59%.
- **Not a different forecast regime** — raw NBM daily-max MAE 1.71 °F in 2023
  against 1.91/1.82, bias less negative (−0.18 vs −0.40/−0.34). **But see the
  selection-artifact thread in [Open threads](#open-threads--carried-forward-not-acted-on)
  — this comparison is not established.**
- KEEP's label distribution is **closer to full climatology** than NARROW's:
  mean 64.6 / sd 17.4 against 63.9 / 18.1, reference 64.2 / 17.1.

**Mechanism — the part this document said was not a given:** the **coverage
feature**, `obs_coverage_24h`, already carried on every row. Not sample
weighting: (c)'s cut has already removed the degraded rows, a continuous
coverage column is strictly more expressive than a boolean flag or a fixed
weight, and any weight function would be an invented constant of the same class
rule 6 rejects elsewhere.

**Rejected alternatives.** *Narrow to 2024–2025* — buys a balanced seasonal
spread (50–61 days every month) and a fuller freezing tail in relative terms,
but costs 28% of the sample and a full year of seasonal variation for a
seasonal bias correction with a documented sign flip (Apr −1.01 °F, Jun
+1.44 °F); the absolute freezing-day count barely moves either way (25 → 24).
*Keep with sample weighting* — addresses the dilution directly but requires
choosing a weight function that nothing measured supports.

**Costs accepted, and they are all one fact.** 2023-11 is wholly absent and
2023-06/2023-12 retain 11 days each, so KEEP is seasonally uneven (Nov 60 vs
May 89), 2023's own retained subset skews **+1.4 °F warm** against its full
year, and freezing days fall from **3.5% to 2.6%** of the sample. In absolute
terms the freezing tail is unchanged (**24 → 25 days**) — the dilution is a
relative-weight effect, addressable by stratification at training time rather
than by discarding a third of the data. All three costs trace to the gap that
is decision (b)'s subject.

### (b) RESOLVED — no backfill; the 2023 gap is accepted as-is

**Confirmed at the gate, session 5, after fact-finding rather than argument.**
The kickoff required establishing what NCEI ISD actually holds before any
proposal; that probe was run read-only, wrote nothing to `data/raw/`, and
settled the question on its own.

**Station identity established independently** (rule 9 — looked up, never
derived): ISD `725053-94728` = CENTRAL PARK, ICAO KNYC, 40.779/−73.969 —
matching the coordinates recorded for Central Park in stage 3 — period of
record 2005-01-01 → 2025-08-27. Four WBAN-94728 entries exist; only this one
covers 2023.

**ISD does hold 2023-11 — but hourly, not sub-hourly.** 812 rows, of which 781
are observations (719 `FM-15` METAR + 62 `FM-16` SPECI):

| | |
|---|---|
| Median gap between observations | **60 min** |
| Gaps at ~60 min | **85.6%** |
| Observations landing at :51 past the hour | **717 of 781** |
| Temperature present, plausible | all 781, 27.0–66.9 °F |
| **30-min bins meeting stage 1's `min_obs_per_bin: 5`** | **0 of 1,440 (0.0%)** |
| Most observations in any one bin | 3 |

Stage 1's 1-minute feed supplies up to 30 readings per bin. **ISD would
populate zero bins** under the existing threshold. The sub-hourly gaps that do
exist are the 62 SPECIs — event-triggered special reports, issued *because
conditions changed*, so they sample non-randomly toward volatile weather.

**And there is no 1-minute route at all.** NCEI's own ASOS one-minute
archive — the upstream product IEM's 1-minute feed derives from — holds KNYC
for 2023-08, -09, -10, -12 and 2024-01, -02, and **not for 2023-11** (0 of 889
station files that month). The gap is upstream of IEM, not an IEM artifact.

**Decision: no backfill, from ISD or any other source.** The gap is accepted
as it stands. **This required no code change** — 2023-11 was already absent
from stage 1's output long before stage 4 existed, so the decision formally
closes the question rather than triggering any exclusion logic. Verified
against the delivered table:

| | rows |
|---|---|
| Stage 1 bins in local-standard Nov 2023 carrying a temperature | **0** of 1,440 |
| Feature rows whose own `local_day` is in Nov 2023 | **0** |
| Feature rows with `target_today` in Nov 2023 | **0** |
| Feature rows with `target_tomorrow` in Nov 2023 | **1** |

That single row sits on 2023-10-31 and predicts 2023-11-01. Its features come
entirely from October and its label from CLI; it never touches a November
observation, which is exactly what the `tomorrow` target's causality guarantee
promises.

### The gap is wider than the question assumed — measured, not inherited

(b) was posed as "backfill **2023-11**", but the actual hole runs
**2023-10-30 11:30 → 2023-12-21 00:30 local standard — 51 days 13 hours**,
taking the last two days of October and the first twenty of December with it.
It is the longest gap in stage 1's series. `data_extraction.md` had recorded
this same gap twice without either statement referring to the other — once as
"2023-11 is entirely absent" and once as a "longest 51.5 days" gap attributed
to a **2025** date range. That mis-attribution is corrected there; this is the
authoritative description.

**The December portion was then checked too, so the finding covers the whole
gap rather than only the month the question named.** NCEI's ASOS one-minute
archive publishes two pages per station-month — pg1 (precipitation and wind)
and **pg2, which carries temperature**:

| month | pg1 | pg2 (temperature) |
|---|---|---|
| 2023-08 / -09 / -10 | present | present |
| **2023-11** | **absent** | **absent** |
| **2023-12** | present | **absent** |
| 2024-01 / -02 | present | present |

The 2023-12 pg1 file that does exist holds **15,666 records covering only
2023-12-21 00:32 → 2023-12-31 23:59** — eleven days, nothing for December 1–20.
The pg2 file for that month does not exist at all: a direct request returns
**404**, it is absent from an 871-file listing, and sort-order neighbours
(`KNUI`, `KNYG`) confirm where it would sit.

**So no 1-minute data of any kind exists for KNYC across the December 1–20
portion either, and no temperature-bearing page exists for December at all.**
The open thread is closed: the "no source exists" finding now covers the entire
51.5-day gap, not just November.

Two things that independently corroborate stage 1: the NCEI pg1 file begins at
**2023-12-21 00:32** local standard and stage 1's first populated bin after the
gap is **2023-12-21 00:30** — the same instant. Stage 1's gap boundary faithfully
mirrors the archive rather than reflecting a fetch failure.

**One claim narrowed for accuracy.** Stage 1 *does* carry temperature for
2023-12-21 onward, while NCEI's pg2 for that month is absent entirely — so IEM's
1-minute temperature does not come solely from these NCEI monthly files, and
calling NCEI simply "upstream of IEM" was a simplification. The accurate
statement is narrower and still sufficient: **neither public archive holds
1-minute data for this gap.**

## What stage 4b produced

**A standing validation suite for stage 4's feature table** — [tests/](../tests/),
run with `pytest` — plus two inspection views (a per-feature stats table and a
null-rate-by-month heatmap). No modeling; that stays out of scope. Full detail:
[feature_engineering.md](feature_engineering.md#stage-4b--feature-table-validation).

### The one build change — drop rows unlabelled on BOTH targets

`assemble.build` now drops a row that has no CLI label for `today` *and* none
for `tomorrow` — it trains nothing. **24 rows, all on 2025-06-02**, whose
`today` (2025-06-02) and `tomorrow` (2025-06-03) are the two consecutive days
absent from CLI (stage 3). Delivered table **21,563 → 21,539 × 68**; the
21,491 usable-for-both count is unchanged. A row missing *one* label is still
kept. `verified-this-session`: `build()` reports the count and
`validate.assert_every_row_trains_something` re-checks the invariant on the
finished frame; a general test asserts no both-unlabelled row survives, not
tied to this date.

Found while writing the schema test — the stage-4 kickoff had assumed "not
both missing" without anticipating two consecutive missing CLI days. Taken to
a gate before touching `build()`.

### What the suite locks

- **Causality, brute-force, per target** — `obs_bins_24h`, `obs_tmpf_max_24h`,
  `day_tmpf_max_so_far`, `prev_day_tmpf_max` recomputed straight from stages
  1–3 with plain pandas on a 500-row sample and diffed against the pipeline;
  no observation/forecast timestamp ≥ cutoff; previous-completed-cycle rule;
  `tomorrow` blind to its own day. This is the method that caught the three
  stage-4 defects, now standing.
- **Gap-induced staleness** — against synthetic series with deliberate
  multi-day holes (production data does not reliably contain a wholly-empty
  trailing window): an empty window reports empty and never inherits a stale
  summary; the running max survives one empty trailing bin; the
  grid-completeness assertion is live.
- **Coverage / (c) regression** — null-rate knee at 50%, hour-neutral
  (|skew| < 3%), target-independent; `obs_coverage_24h` equals its bin count
  over 48; the delivered table clears the cut.
- **Schema** — unique `(local_day, hour_lst)`, every hour present pre-cut,
  targets are day / day+1, no row missing both labels, delivered shape.
- **Idempotency** — `build()` deterministic, a fresh build equals the on-disk
  table, `--no-fetch` round-trips network-free (sockets hard-blocked), the
  coverage cut is a pure filter, `--no-coverage-cut` superset filters to the
  cut, the build script round-trips.

`carried-in-unverified`: none. `verified-this-session`: every bullet above,
plus the build change, plus the `--no-fetch` / `--no-coverage-cut` round-trips
and idempotency (re-confirmed here, previously demonstrated by hand in
stage 4).

**Deliberately not in this suite:** config load-time guards
(`observation_lag_bins ≥ 1`, the decision-(c) no-invented-threshold). They are
load-bearing but were not part of what stage 4 verified by hand, so they are
left for a separate, explicitly-scoped change rather than folded in here.

### Inspection views added — two, deliberately minimal

`feature_summary_stats` — one table: null% · mean · std · min/p25/p50/p75/max ·
Spearman ρ vs both CLI labels, for every engineered feature. This carries both
the per-feature **quality** view and an early **features-vs-label signal**
screen (the ρ columns) in one artifact.

`feature_nulls` — a month × feature heatmap of null rate, for the 20 features
that ever null. The one thing the table cannot show: null rate **over time**, a
gap-staleness regression tripwire.

**Decided → superseded, recorded not vanished:** an earlier draft also built
`feature_distributions` (a histogram per numeric feature) and
`feature_label_signal` (a ρ bar chart plus six binned-mean panels — the
right-side panels plotted 12 quantile-bin means of the feature against the mean
label, verified as binned means, ~12 points not 21k). Both were **dropped for
volume** at review: the histograms' information is the table's five quantiles +
std, and the ρ bars duplicate the table's ρ columns. The binned-mean panels
were a modeling-adjacent extra, not validation. Not re-add without a reason.

### The trailing-window null gradient — expected, explained, not a defect

`obs_tmpf_{max,mean,trend}_{1,3,6,12,24}h` null on **13.1 / 9.2 / 5.3 / 0.1 /
0.0 %** of delivered rows — monotone with window length. Each is a
`rolling("{N}h", closed="right", min_periods=1)` over the **complete** 30-minute
grid, so it is null only when *every* bin in the window is absent, and an
`N`-hour window is `2N` bins (2 → 6 → 12 → 24 → 48). Post-(c)-cut a row keeps
≥24 of its trailing 48 bins but they can cluster in the older half, leaving the
most recent one or two empty — a short window nulls far more often.
`verified-this-session` by recompute: `obs_tmpf_max_1h` is null on 99.9% of the
rows whose two most-recent grid bins are both absent; `_24h` never nulls. Rule 7
holds — nothing filled. Full detail in
[feature_engineering.md](feature_engineering.md#the-trailing-window-null-gradient-is-expected-not-a-defect).

## What stage 5 produced

Two SEPARATE ordinal logistic regressions (never combined/multi-output): one
for `tmax_f_today`, one for `tmax_f_tomorrow`. Full per-gate rationale lives
in `config.yaml`'s `model:` block comments (split, ordinal bin width, spline
df, distribution); this section is the result summary.

| | | |
|---|---|---|
| Predictors | 40 per model | obs/day/prev-day features + the model's OWN target's `fcst_{today,tomorrow}_*` block only (never the other target's forecast columns); excludes timestamps/identifiers and `label_product_*` (generated by the CLI bulletin itself — would leak label existence/revision) |
| Missing data | complete-case row drop | rule 7 bans filling a missing feature value; narrowing columns was out of scope. Cost: today 24.5% of labelled rows, tomorrow 17.2% |
| Ordinal categories | 1°F wide | CLI's native whole-degree resolution, not an invented threshold |
| Split | chronological, day-keyed, 70/15/15 | train ≤2025-03-03 (676 days), val ≤2025-07-29 (145 days), test >2025-07-29 (146 days) |
| Model | `statsmodels.OrderedModel(distr='logit')` + `patsy` natural cubic spline (`cr()`, df=5) per predictor, no ridge (`alpha=0`) | swept `spline_df ∈ {3,5,7}` and ridge `alpha ∈ {0,1,10}` against val MAE — df=5/alpha=0 already the minimum on both axes for both targets; no config change from the first-pass default |
| Convergence | both **converged** (`warnflag=0`) | `lbfgs`, `maxiter=8000` (2000 was not enough — confirmed via `mle_retvals`, not assumed) |

Test touched exactly once, both models, after the split and hyperparameters
were locked:

| target | val MAE | val QWK | test MAE | test QWK | baseline test MAE |
|---|---|---|---|---|---|
| today | 1.701°F | 0.988 | **1.268°F** | 0.995 | 1.459°F |
| tomorrow | 2.045°F | 0.982 | **1.583°F** | 0.993 | 1.662°F |

Both models beat the NBM single-feature baseline (`fcst_*_txn_f`) on val and
test. Test scored meaningfully better than val for both targets **and for the
baseline itself** — not model-specific: test's period (Aug–Dec 2025) is an
easier stretch to forecast than val's (Mar–Jul 2025), so the model's edge over
baseline is smaller on test (13%/4.8%) than on val (19%/10.8%).

New: `config.yaml`'s `model:` block; `src/wx/model/` (`config`, `splits`,
`features`, `missing`, `ordinal`, `evaluate`); `scripts/train_model.py`
(default `--maxiter 8000`); `scripts/tune_model.py` (one sweep cell per
invocation, not wired into `train_model.py`).

## What stage 6 produced

**Two inspection views, no model change.** `model_pit` and
`model_residual_vs_level` in `scripts/inspect_views.py`, each faceted model
(today, tomorrow) × split (train, val). Config, split, predictors, tuning and
the locked models are exactly stage 5's; `config.yaml` is untouched.

- `src/wx/model/diagnostics.py` refits each locked model (same split,
  predictors, complete-case rule, train-only categories, `maxiter=8000`) and
  returns per-row expected value, mode, NBM baseline and the predicted CDF at
  the label (`P(Y ≤ y−1)`, `P(Y ≤ y)`).
- `src/wx/model/diagnostics_cache.py` is a **render cache only** (gitignored,
  `inspect_out/model_predictions_<target>_<key>.parquet`), never a model input.
  Key = hash of the `model:` config block, predictor list, git SHA, bytes of
  `src/wx/model/*.py`, feature-table size+mtime, and fit kwargs; a miss refits
  and deletes that target's stale files; `--refresh` forces a refit. A cold
  fit costs ~13 min (today) + ~28 min (tomorrow). Residual risk: a change to a
  module outside `src/wx/model/` that the fit depends on does not invalidate.

**Gate outcomes (session 8).** PIT: non-randomized mean-CDF (Czado et al.),
10 bins, no sampling band — rows are autocorrelated within a day, so only gross
shape is interpretable. Rejected: randomized PIT (seed-dependent picture),
mid-PIT (humped even when calibrated). Residual: expected − label, 5 °F buckets
of the **model's** predicted level, buckets <20 rows suppressed, baseline
(`txn − label`) grouped by the same model level on the same rows (it is NBM
error on the rows the model placed in each bucket, not NBM error at that
temperature). Cache: allowed only if self-invalidating.

**Rows scored (complete-case):** today train 11,311 / val 2,621; tomorrow train
12,376 / val 2,886. `verified-this-session`.

**Test was never scored.** Test rows are filtered out before any
`predict_proba`; both predicted frames hold 0 test rows and end at 2025-07-29
(`val_end`). `verified-this-session`.

### The observation — not a diagnosis

**Both models are well-calibrated in-sample but run warm out-of-sample** (val,
Mar–Jul 2025). Train PIT is flat; val PIT is skewed to low values (first bin
≈1.8 today, ≈1.4 tomorrow against a flat 1.0) — the label lands in the lower
tail of the predicted distribution — and the val residuals (expected − label)
are positive in most buckets, which agrees independently. `verified-this-session`
as a reading of the plots.

**The cause was NOT tested.** Seasonal shift versus overfit is undetermined, and
nothing here implies or recommends a bias correction or any model change. It
does not bear on (a), (b) or (c). `carried-in-unverified` as to cause.

**Thin-tail caveat.** The extreme val buckets hold as few as ~21 rows
(today val): read direction only, not magnitude, and read the tails from the
in-sample train facets.

### Verified behaviors

- Cache hit: second render ~2 s. `--refresh` refits (not a hit) and reproduces
  both plots and both predicted frames **byte-identically**. `verified-this-session`.
- A cache miss after a source edit was not exercised. `carried-in-unverified`.
- The `HessianInversionWarning` appears on every fit; both fits converge
  (`warnflag=0`, raised on failure otherwise). Its cause is **uninvestigated**
  and carried in from stage 5. `carried-in-unverified`.

## Open threads — carried forward, not acted on

None of these blocks modeling. They are recorded so they are not rediscovered
from scratch.

- **The gate (a) selection artifact — NOT tested.** 2023's raw NBM daily-max
  error is *better* than 2024/25 (MAE 1.71 vs 1.91/1.82 °F), which was read as
  evidence that 2023 is a thinner year rather than a different regime. But
  2023's retained days are its **better-covered** ones, and archive outages may
  correlate with weather — so the comparison may be measuring which days
  survived rather than a real regime difference. Settling it needs a
  matched-day comparison, which was not run. Do not cite 2023's better error as
  established until it is.
- **`SOD`/`SOM` contamination risk in the ISD file.** The ISD CSV probed for
  (b) contains Summary-of-Day rows alongside the observations. That series is
  exactly what stage 3's Gate 0 rejected as a label source — GHCN's `W` source
  flag *is* ISD SOD, not CLI. Nothing in this project has touched it, and
  nothing should: rule 1 admits only the CLI daily max. Flagged because the
  rows sit in the same file as the observations and would be an easy accident
  for anyone who opens that source later.
- **Mixing-provider / event-triggered sampling bias.** Moot now that (b)
  resolved to no backfill, but recorded so it is not re-derived if a different
  backfill source is ever proposed. Splicing a second provider into one series
  is not a cleanup step: ISD's sub-hourly observations are **SPECIs**, issued
  because conditions changed, so they over-sample volatile weather. Joining
  them to a regular 1-minute-derived grid biases every aggregate computed
  across the join — a sampling problem, not merely a resolution mismatch.
- **One portion of the gap was never probed.** NCEI's one-minute archive *does*
  hold a KNYC file for **2023-12**, while stage 1's series is empty until
  2023-12-21. Whether that file covers 1–20 December was **not checked** — (b)
  resolved to pursue no source, so it was left alone. Named here because the
  "no data exists" finding is established for **November only**, not for the
  whole 51.5-day gap.

## Scope boundary

Sessions 1, 2 and 3 were data extraction only, and stayed there. Session 5
added stage 4's feature layer and resolved (a), (b) and (c). Session 7 added
stage 5's two models. Session 8 added stage 6's two diagnostic views. Not built, deliberately: backtest, trading logic,
live/real-time feed.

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

python scripts/build_features.py                     # stage 4: feature table (no network, ever)
python scripts/build_features.py --no-coverage-cut   # write every row, skip decision (c)'s cut (audit)
python scripts/build_features.py --config PATH       # alternate config.yaml

pytest                                       # stage 4b: validation suite (pytest.ini: testpaths=tests, -q)
pytest -m "not slow"                         # skip the checks that shell out to the build script

python scripts/train_model.py                        # stage 5: both models, train + val reported
python scripts/train_model.py --target today         # one model (today | tomorrow)
python scripts/train_model.py --maxiter 8000         # default; 2000 does not converge
python scripts/train_model.py --method lbfgs         # default optimizer
python scripts/train_model.py --eval-test            # ALSO scores test -- one time only, off by default

python scripts/tune_model.py --target today --spline-df 5 --alpha 0   # one sweep cell; the three are required
python scripts/tune_model.py ... --maxiter 2000      # default here (ranking proxy, unconverged); also --method, --config

python scripts/inspect_views.py --list               # list views, render nothing
python scripts/inspect_views.py                      # render every available view to inspect_out/
python scripts/inspect_views.py --views NAME [NAME]  # only the named views
python scripts/inspect_views.py --refresh            # stage 6 views: ignore render cache, refit (~13 + ~28 min)
python scripts/inspect_views.py --dark               # dark surface
python scripts/inspect_views.py --week YYYY-MM-DD    # sample-week view period
python scripts/inspect_views.py --out DIR            # output directory (default inspect_out/)
```

`build_features.py`, `train_model.py` and `tune_model.py` take `--config`.
`train_model.py` and `tune_model.py` read only the feature table; `tune_model.py`
never writes `config.yaml`. Stage 6 views refit the models on a cache miss, so
a first render is slow; later renders are ~2 s. See
[modeling.md](modeling.md) and [diagnostics.md](diagnostics.md).

Uses the `machine_learning` conda env. [environment.yml](../environment.yml)
bootstraps Python 3.13.13 and pip, then defers to
[requirements.txt](../requirements.txt), the single source of exact pins
(captured from the live env): `conda env create -f environment.yml` from the repo
root, or `pip install -r requirements.txt` without conda.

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
