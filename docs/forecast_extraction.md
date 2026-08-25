# Stage 2 — Forecast extraction

Pulls **archived as-issued** NBM forecasts for Central Park (KNYC) from the Iowa
Environmental Mesonet MOS archive and keys them by issue time, target time and
lead time. These are the inputs for a model that **adjusts** an existing
forecast — bias correction and calibration — rather than forecasting from
scratch. Nothing here builds features or models anything.

## The hard rule for this stage

> **Archived as-issued forecasts only. Never reanalysis.**

ERA5 and every other reanalysis product is constructed *using observations from
after the valid time*. Training on one leaks future information: the backtest
looks excellent and the live model fails, because at prediction time the
information that made the backtest work does not exist yet.

Every row in this table is what a model actually predicted at a stated point in
time, before the outcome was known. The check is mechanical and printed on every
build: `lead_hours > 0` for every row, minimum observed lead **+5h**.

This also rules out a source that looks tempting: **Open-Meteo's Historical
Forecast API**. It is not reanalysis, but it stitches each valid hour from the
*freshest* run available, so the effective lead is ~0–24h and is not recorded.
Use the Previous Runs API (fixed `_previous_dayN` offsets) if that source is
ever added. It is not used here.

## Run it

```bash
python scripts/build_forecasts.py              # fill cache gaps, rebuild, validate
python scripts/build_forecasts.py --no-fetch   # rebuild from cache, no network
python scripts/build_forecasts.py --force      # re-download every month
```

## Source

```
https://mesonet.agron.iastate.edu/cgi-bin/request/mos.py
    ?station=KNYC&model=NBS&sts=2024-06-01T00:00Z&ets=2024-07-01T00:00Z&format=csv
```

Two NBM (National Blend of Models) products, both **point-station** forecasts:

| Model | What | Leads | Step |
|---|---|---|---|
| `NBS` | NBM short range | 5–71h | 3-hourly |
| `NBE` | NBM extended | 17–359h | 12-hourly |

Runs are archived at **01, 07, 13, 19 UTC** — four cycles a day, not hourly.
(Before 2020-02-25 the service archived 00/07/12/19; that is outside our range.)

### The run hours have since changed — read before extending the range

Measured against the live service on 2026-08-14:

| Period | NBS | NBE |
|---|---|---|
| through **2026-04** | 01/07/13/19Z | 01/07/13/19Z |
| from **2026-05** | 00/06/12/18Z | **00/12Z only** |

Probed at monthly intervals: 2026-04-15 still returns 01/07/13/19; 2026-05-15
returns 00/06/12/18. The transition falls between those dates.

**This does not affect the 2023–2025 dataset**, which is entirely inside the
old regime, and `forecast.nbm.run_hours_utc: [1, 7, 13, 19]` is correct for it.

> **2026-05 is a HARD BOUNDARY for any range extension. Do not widen
> `date_range` past it and assume the panel is homogeneous.**

Updating `run_hours_utc` is the smallest part of the problem, and treating it as
the whole fix is the mistake to avoid:

- **NBE halves.** It drops from four cycles a day to **two (00/12Z only)**. A
  range spanning the boundary silently contains two different sampling
  cadences for the same model — roughly half as many extended-range forecasts
  per day after the change. Any per-day count, any "forecasts available at
  lead N" feature, and any sample weighting computed across the boundary is
  comparing two different regimes.
- **Every lead time shifts by an hour.** Runs move 01→00, 07→06, and so on, so
  the lead-hour grid after the change is offset from the one before it. Lead
  time is part of the key, so the same nominal `lead_hours` value means a run
  issued at a different time of day either side of the boundary.
- **The run-coverage report is the tripwire**, not the fix. It reads run hours
  from config, so a stale value shows every cycle as missing rather than
  failing silently. Believe it and treat the extension as a regime change.

The honest options for a range that crosses it are: stop at 2026-04, model the
two regimes separately, or carry an explicit regime flag. None of those is a
config edit.

**The station id is `KNYC`** for this service — unlike the 1-minute ASOS
endpoint, which files the same station under `NYC`. As in stage 1 this is an
explicit per-station config value and is **never derived**:

```yaml
forecast:
  nbm:
    station_id: KNYC
```

The two services genuinely disagree about this station's id. That is the whole
argument against derivation rules: a "strip the leading K" shortcut would be
right for one endpoint and wrong for the other.

### Why this source, and what it costs

Checked before fetching anything:

| Candidate | Verdict |
|---|---|
| **IEM NBM archive** | Full 2023–2025 coverage at KNYC, already °F, point-station (no grid offset), ships a spread term. **Chosen.** |
| Open-Meteo Previous Runs | GFS covers 2023+, but ECMWF/ICON only from 2024 — a ragged panel. Deferred. |
| Open-Meteo Ensemble | Rolling ~3-month window only. Historical members **do not exist** there. |
| NOAA GEFS reforecast v12 | Archive ends 2019-12-31. Does not cover our range. |
| GFS MOS (`AVN`) at KNYC | Returns a bare header — not carried for this station. |

**There are no ensemble members in this table, and that is a real reduction
against the original intent.** Member-level history for 2023–2025 is only
available from operational GEFS GRIB2 on AWS, which would take on the order of
millions of byte-range requests to subset to a point. Instead NBM ships
`tsd`/`xnd`, a forecast **standard deviation**.

That substitution carries an assumption worth naming: a standard deviation is a
Gaussian summary, so bucket probabilities derived from it **assume normality**,
where actual ensemble members would let the distribution be whatever it is.
Revisit only if tail calibration fails.

## The day boundary — the finding that matters most

> **The daily window is local STANDARD time, year round. Not the IANA zone.**

NWS climate reports run midnight-to-midnight **local standard time**, so during
daylight saving the day runs **1 AM to 1 AM local**
([NWS Weather Observations FAQ](https://www.weather.gov/lot/weather_observations_faq)).
Implementing the window as `America/New_York` instead would shift it by an hour
for roughly eight months a year.

Measured on stage 1's observed series, that hour is not cosmetic:

| Scope | Days where the two windows give a different daily max | Worst |
|---|---|---|
| All days, 2023–2025 | 36 / 960 (3.75%) | 8.0 °F (4.44 °C) |
| Well-covered days only (≥40 of 48 bins) | 13 / 677 (1.92%) | 4.0 °F (2.22 °C) |
| Apr–Sep, all years | 27 / 500 (5.40%) | — |
| Apr–Sep 2025 | 9 / 175 | — |

The structural confirmation: **all 36 disagreeing days fall inside EDT, none in
standard time** — exactly the signature the mechanism predicts. Worst case is
wider than a 2 °F bucket, so this is a decision that can move which bucket
settles, not a rounding detail.

### Which local day a forecast describes

NBM's `txn` carries the max/min, and appears only at two valid hours: **00Z is
the daytime maximum, 12Z the overnight minimum** (means 62.2 °F vs 49.5 °F over
the archive). Scoring the shortest-lead forecast against observed daily max
under each candidate alignment:

| Day offset | Best MAE | Worst MAE |
|---|---|---|
| **0** — `txn` valid 00Z on D+1 is local day D's max | **1.90 °F** | 2.06 °F |
| +1 | 5.44 °F | 5.89 °F |
| −1 | 5.86 °F | 6.06 °F |

Offset 0, decisively. 00Z lands at 19:00 local standard time on the day being
described, so the plain local-standard-day mapping already returns the right
day — the −1 relationship is a property of where 00Z sits, not a correction.

### What the data could *not* settle

Standard time versus the IANA zone is **not** resolvable from this comparison.
All four candidate windows scored within 0.17 °F of each other, and on the seven
2025 days where they disagree the mean absolute error was **4.000 °F against
both, identically**. Forecast error (~2 °F) swamps a 1 °F window difference.

The question is answered by the NWS convention, not by measurement. That is
precisely why the offset is an explicit config value with a load-time check
rather than something inferred:

```yaml
station:
  timezone: America/New_York        # validation target only
  standard_utc_offset_hours: -5     # what actually defines the window
```

`load_config` compares the stated offset against that zone's real January
offset and raises if they disagree. A wrong value would not error anywhere
downstream — it would silently shift every day boundary by an hour.

## Units

**Canonical unit is °F. No conversion happens anywhere in this stage.**

NBM ships whole-degree Fahrenheit integers, stage 1 is °F, CLI labels are °F,
and the buckets are °F. Converting to °C would turn `56` into `13.333…` —
manufacturing three decimals of precision on a quantity the source only knows
to 1 °F, and destroying the integer lattice that matters for calibration. A
forecast of "56" is a 1 °F-wide cell, not a point.

The cost, stated plainly: a future non-°F source (Open-Meteo is °C) must be
converted **on ingest to the derived layer**, using `F = C * 9/5 + 32`, at full
float precision. The raw layer always stores source-native units, so no
conversion is ever baked into cached bytes.

## Output schema

`data/processed/KNYC_forecasts.parquet` — **201,445 rows**, keyed by
`(issue_time, target_time, lead_hours, model, member)`.

| Column | Meaning |
|---|---|
| `issue_time` | UTC time of the model run that produced the row |
| `target_time` | UTC time the forecast is valid for |
| `lead_hours` | `target_time - issue_time`, hours. Part of the key, never a fixed choice |
| `model` | `NBS` or `NBE` |
| `member` | Always `det`. NBM is deterministic; see the spread note above |
| `station` | `KNYC` |
| `target_local_day` | Local **standard**-time calendar day the row describes |
| `txn_kind` | `max` (00Z), `min` (12Z), or null |
| `tmp` / `tsd` | Temperature forecast and its standard deviation, °F |
| `txn` / `xnd` | Max/min forecast and its standard deviation, °F |
| `dpt` / `dsd` | Dewpoint forecast and its standard deviation, °F |

`target_local_day` extends to 2026-01-15, past the configured range. That is
correct: runs issued at the end of December legitimately forecast into January.

### Fields left in the raw layer

The derived table carries the **10-field intersection** of what NBS and NBE both
provide. Left in raw: 34 columns (NBS) and 24 (NBE) — sky cover, wind,
precipitation, snow, visibility, aviation flight categories.

Two reasons, and the second is the decisive one. First, a temperature adjustment
model does not need them yet. Second and more important: **NBS and NBE have
different column sets**, so a union table would carry structurally-null columns
where "this model never had this field" is indistinguishable from "this value is
missing." Subsetting avoids manufacturing that ambiguity.

> **Sky cover and wind are an ANTICIPATED WIDENING, not fields judged
> unnecessary.** Clear-and-calm versus overcast-and-windy is a strong signal for
> a daily maximum, and a feature session will very likely want them back. Do not
> read "left in raw" as "considered and rejected." Widening is a `--no-fetch`
> replay, at no network cost and no loss of history.

## Missing runs — nothing was filled

Expected 4,384 cycles per model (1,096 days × 4 runs). Present: 4,380 each.

| Model | Missing cycles |
|---|---|
| NBS | 2024-05-31 19Z, 2024-06-05 19Z, 2024-10-15 13Z, 2025-06-20 07Z |
| NBE | 2024-06-05 19Z, 2025-04-14 07Z, 2025-06-20 07Z, 2025-09-13 07Z |

**0.09% per model, all isolated single cycles, no day missing all four runs.**
They are left absent and printed on every build. Nothing is filled,
interpolated, substituted, or carried forward from a neighbouring run — because
lead time is part of the key, an absent run simply means those
`(issue_time, lead)` cells do not exist, and every affected target day still has
three other runs at that lead band.

## Re-transmitted cycles

The archive holds two transmissions of two cycles: **2023-06-18 01Z** (NBE) and
**2025-10-14 07Z** (NBS and NBE) — 50 duplicated keys, 100 rows.

- 46 keys: both copies identical across every carried column. Collapsed
  losslessly.
- 4 keys: copies disagree by exactly 1 °F (`tmp` 61 vs 60, `txn` 58 vs 59,
  `tmp` 51 vs 50), all in the 2025-10-14 07Z cycle.

**Convention: the later transmission is kept.** It is a **corrected bulletin**,
which means it **may not be what was actually available at trade time** — the
earlier transmission is what a live system would have seen first. At 4 rows in
201,445 this is immaterial to any result, but the convention is recorded here
rather than left to be inferred later.

Net: 50 rows dropped, 201,495 → 201,445. Duplicate keys after: 0.

## Sanity check against stage 1 — the bias is the point

35,195 forecast/observed pairs, comparing forecast `txn` (max) against stage 1's
observed daily max. **This is a comparison only. Neither dataset was corrected
or reconciled to the other.**

| Lead | Bias °F | MAE °F | sd |
|---|---|---|---|
| day 1 | −0.78 | 1.97 | 2.65 |
| day 2 | −0.78 | 2.13 | 2.86 |
| day 3 | −0.78 | 2.41 | 3.21 |
| day 5 | −0.65 | 3.20 | 4.31 |
| day 8 | −0.67 | 4.52 | 6.04 |
| day 11 | −0.56 | 5.53 | 7.26 |

Pooled bias **−0.69 °F**, MAE 3.45 °F, sd 4.88. Within ±2 °F: 51.5%; within
±4 °F: 73.9%.

**Finding 1 — the bias is flat across lead time while MAE triples.** Bias moves
only from −0.78 to −0.56 between day 1 and day 11, while MAE goes 1.97 → 5.53.
A bias that does not decay with lead is **not forecast difficulty** — difficulty
grows with lead, and this does not. It is a systematic offset, which is exactly
what a bias-correction layer exists to remove.

**Finding 2 — the offset flips sign seasonally, so a single global intercept is
the wrong correction.**

| Month | Bias °F | | Month | Bias °F |
|---|---|---|---|---|
| Jan | −1.15 | | Jul | −0.65 |
| Feb | −0.48 | | Aug | +0.48 |
| Mar | −1.58 | | Sep | −0.23 |
| **Apr** | **−1.93** | | Oct | −1.14 |
| May | +0.54 | | Nov | −1.15 |
| **Jun** | **+0.93** | | Dec | −1.76 |

April runs −1.93 °F and June +0.93 °F — a 2.9 °F swing. A single fitted
intercept would be wrong in both directions depending on the month.

**Caveat, and it matters.** These magnitudes are measured against **stage 1's
30-minute binned observations, not CLI**. Per
[the hard downstream rule](STATE.md#the-hard-downstream-rule), CLI is the label
source. Binning to 30 minutes can only ever *lower* an observed max relative to
the true instantaneous peak, which biases this comparison toward looking
warm-forecast. Treat these numbers as **indicative of structure, not as the
true bias to correct**. The structure — flat in lead, flipping in season — is
the robust part; the exact magnitudes are not.

## Layout

| Path | Role |
|---|---|
| [config.yaml](../config.yaml) | `forecast:` block — station id, models, URL, run hours |
| [src/wx/http.py](../src/wx/http.py) | Shared throttle + retry/backoff (extracted from stage 1) |
| [src/wx/forecast/config.py](../src/wx/forecast/config.py) | YAML → frozen dataclasses, validated on load |
| [src/wx/forecast/nbm_client.py](../src/wx/forecast/nbm_client.py) | MOS endpoint params and body validation |
| [src/wx/forecast/nbm_parse.py](../src/wx/forecast/nbm_parse.py) | CSV → typed frame, every column kept |
| [src/wx/forecast/cache.py](../src/wx/forecast/cache.py) | One parquet per model per month |
| [src/wx/forecast/fetch.py](../src/wx/forecast/fetch.py) | Backfill loop; decides what to skip |
| [src/wx/forecast/keys.py](../src/wx/forecast/keys.py) | Issue/target/lead keys and the local-standard-day mapping |
| [src/wx/forecast/build.py](../src/wx/forecast/build.py) | Raw → keyed table; dedupe |
| [src/wx/forecast/validate.py](../src/wx/forecast/validate.py) | Printed coverage, run and sanity report |

Raw cache: `data/raw/forecast/KNYC/nbm/<model>/YYYY-MM.parquet` — 72 files
(36 months × 2 models). **Immutable.** Every derivation replays from it with
`--no-fetch`, at no cost to the service and no loss of history. Never edit
files under `data/raw/` in place.

## Architecture notes

- **Shared HTTP.** `src/wx/http.py` was lifted out of `iem_client.py` as a pure
  move when this stage needed the same throttle and backoff against the same
  host. Stage 1 was re-verified afterwards: idempotency reports `cached=36`, the
  rebuild produces 52,534 bins / 38,817 populated, and the raw-file hash is
  unchanged.
- **Idempotent.** A complete month on disk is never re-requested; a second run
  reports `cached=72`. An interrupted backfill resumes.
- **Archive lag: measured, not assumed.** This stage reuses stage 1's
  `date_range.lag_days: 3` to decide when a month has stopped growing. That
  value was measured for the 1-minute ASOS archive (18–36h), so it was checked
  here too rather than left borrowed: on 2026-08-14 the newest archived MOS run
  for KNYC was **4.9h old** for both NBS and NBE. The MOS archive is therefore
  roughly *five times fresher* than the one the constant was derived from, and
  a 3-day window is conservative by a wide margin — it costs a few redundant
  requests near the range end and cannot cause a month to be cached
  incomplete. Left shared rather than split into a per-source value, because
  one conservative number is easier to reason about than two tuned ones.
- **The 40-bin comparison cut is duplicated on purpose.** It appears in both
  `forecast/validate.py` and `scripts/inspect_views.py` rather than being
  shared from one module. A single importable constant would read as *the
  project's* per-day coverage threshold — which was open decision (c), resolved
  in session 5 at >= 50% of each model's own causal window (NOT this >=40/48
  cut, which was rejected explicitly), and
  undecided. Two local analysis constants that happen to agree are the honest
  representation. If (c) is ever settled, that is when it earns one home.
- **Chunked and throttled.** Monthly chunks snapped to calendar boundaries, one
  request per 2s, exponential backoff with jitter on 429/5xx.
- **One location.** Everything above is validated for KNYC only.

## A caveat that belongs with the stage 1 spike filter

Not built here — recorded so it is not lost.

[data_extraction.md](data_extraction.md) justifies the loose spike filter on the
grounds that a stray high bin is feature noise and cannot corrupt a CLI-sourced
label. That is true but **incomplete**. It covers two uses of a running max and
misses a third.

If a running max is ever used as a **truncation bound** — zeroing buckets below
what has already been observed — then a single spurious high reading zeroes the
bucket that actually settles. That is not feature noise; it is a hard, confident
error. A prior measurement found a plain running max exceeded the official high
on **1.1% of NYC days, worst case +4.4 °C**, traced to a spurious reading before
a station outage. One mitigation that worked there: keep `max_so_far` as a
feature, but use the running **second**-highest minus 0.6 °C as the bound, which
brought violations to 0.0%.

**Do not build this now** — this stage is extraction only. Weigh it when
truncation is actually on the table.
