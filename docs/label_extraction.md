# Stage 3 — Label extraction

Pulls the official **NWS Daily Climate Report (CLI)** daily maximum
temperature for Central Park (KNYC), 2023-01-01 through 2025-12-31. This is
**the label** — per CLAUDE.md rule 1, the only acceptable source for the
daily-high target. Nothing here is a feature, a model input, or a running max.

## Gate 0 — CLI vs. GHCN-Daily, resolved before any fetch

An earlier, abandoned branch of this project used GHCN-Daily TMAX in place of
CLI without documenting the substitution. This stage does not repeat that.

**Decision: build against IEM's `/json/cli.py` for station `KNYC`.
GHCN-Daily TMAX is rejected as a label source.**

### CLI is directly obtainable

IEM parses the archived `CLINYC` text bulletins (WFO OKX, AFOS PIL `CLINYC`)
into structured JSON:

```
https://mesonet.agron.iastate.edu/json/cli.py?station=KNYC&year=2023
```

Verified against the live service, not assumed:

- Spot-checked 2023-01-04: the JSON gives `high: 66, high_record: 66,
  high_record_years: [1950]`. The underlying archived bulletin
  (`202301050619-KOKX-CDUS41-CLINYC`) reports the same max tying the 1950
  record for that date — exact match.
- One JSON record per station-day, dozens of fields (`high`, `high_time`,
  `high_record`/`_normal`/`_depart`, `low` counterparts, precip, snow, wind,
  sky cover). `high` is a whole-degree °F integer — the project's canonical
  unit, with zero conversion.
- CLI's own definition (NWS convention) is midnight-to-midnight **local
  standard time, year round** — the exact day boundary this project already
  uses (`wx.dayboundary`). Confirmed empirically below, not just asserted.

### CLI vs. GHCN-Daily TMAX for this station

Pulled GHCN-Daily TMAX with attributes for `USW00094728` (Central Park):
every sampled day carries **source flag `W` = "WBAN/ASOS Summary of the Day
from NCDC's Integrated Surface Data (ISD)"**, never `1` (CF6/CLI). For this
station, GHCN-Daily's TMAX is **not derived from the CLI report at all** — it
is NCEI's own resummarization of ISD sub-hourly observations, a different
computation pipeline from the WFO-published climate report. Using it as a
label would be the same category of error CLAUDE.md rule 1 bans (a
computed/summarized max standing in for the official daily max), laundered
through a third party's pipeline instead of this project's own.

Other differentiators found:

| | CLI (chosen) | GHCN-Daily TMAX |
|---|---|---|
| Definition, this station | Official WFO climate report | ISD-derived Summary of the Day (source flag `W`), not CF6 |
| Units | Whole-degree °F natively | Tenths-°C internally; round-trip to °F on ingest |
| Timing | Finalized ~1.35h (median) after the day's own local-standard midnight | Longer NCEI ingest/QC cycle |
| Revision | **Does revise** — 3 confirmed corrections in 1,094 days (0.27%); see [Revision handling](#revision-handling--cli-does-revise-and-heres-what-happens-when-it-does) below | Documented QC reprocessing across later releases |
| Coverage, 2023–2025 | 1,094 / 1,096 days (99.82%) | Not pursued further — rejected on definition grounds first |

### Station identity claims — verified, not assumed

- `USW00094728` = "NY CITY CENTRAL PARK, NY US" (40.779, -73.969) — confirmed
  via the NCEI station detail page. This is Central Park.
- Meteostat's `72506` → WMO 72506 → **`USW00014704` = Otis Air National
  Guard Base, MA**, not Central Park — confirmed. Correctly disqualified as a
  candidate; it was never in the running for CLI extraction anyway since the
  IEM CLI archive is queried by the `KNYC` AWIPS station id, not a Meteostat
  id, but the claim was checked as asked rather than taken on faith.

**Correction to this Gate 0 writeup, made in a follow-up session:** the
original version of this table claimed "no revision mechanism was observed"
for CLI, credited as part of the case against GHCN's revision-prone timeline.
That claim was **wrong** — the initial build found one `CCA` (corrected)
bulletin in-sample, and a systematic re-check (below) found two more. CLI
*does* revise. The claim has been corrected in the table above and the
overall recommendation (CLI over GHCN) is unaffected: revision was one of
five axes compared, GHCN still loses on definition, units, timing and
coverage regardless of how the revision axis resolves, and — as the section
below shows — every confirmed CLI revision left the temperature label itself
unchanged. What changed is that "CLI never revises" is no longer something
this project can claim; "CLI revises rarely, and label-preserving so far" is
the accurate, checked version.

## Revision handling — CLI does revise, and here's what happens when it does

**Confirmed by fetching and diffing every transmission, not assumed from the
correction suffix alone.** A `-CCA` (corrected/amended) AFOS product id means
the WFO re-issued a bulletin — checking whether that changed the *label*
value requires reading both transmissions' text, which this stage now does
automatically for any date that needs it (`src/wx/label/revisions.py`).

**3 of 1,094 label dates (0.27%) carry a CORRECTED bulletin:**

| `local_day` | Original | Corrected | `MAXIMUM` (both) | Label affected? |
|---|---|---|---|---|
| 2024-11-08 | `202411090624-KOKX-CDUS41-CLINYC` | `202411090652-...-CCA` (28 min later) | 69 → 69 | **No** |
| 2024-11-09 | `202411100631-KOKX-CDUS41-CLINYC` | `202411100641-...-CCA` (10 min later) | 54 → 54 | **No** |
| 2025-02-02 | `202502030634-KOKX-CDUS41-CLINYC` | `202502031131-...-CCA` (~5h later) | 31 → 31 | **No** |

In every confirmed case, `MAXIMUM` — the field this stage's `tmax_f` comes
from — is byte-identical across both transmissions. Manually reading the
2025-02-02 pair's full text confirmed the correction was to **snowfall**
(0.5 in → 1.0 in), not temperature. The other two corrections were not
manually read in full, but the parsed `MAXIMUM` line matches exactly, which
is what the label depends on. This is 3 cases, not a rate with enough samples
to generalize from — it does not establish that CLI corrections never touch
temperature, only that the ones observed here did not.

Confirmed how this was found: every cached record's `product` field was
checked for AFOS-id shape (a bare id is `<12-digit-issue-time>-<WFO>-<AFOS>-
<PIL>`, 4 hyphen-separated parts; a correction adds a 5th segment). Exactly 3
of 1,094 records have 5 parts, and all 3 carry `-CCA`. No other correction
suffix (`AAA`/`AAB` amendments, `RTD` retransmissions, etc.) appears anywhere
in this dataset.

### Raw layer — the completeness gap this stage originally had, now closed

The main pipeline's raw cache (`cache.py`, `data/raw/label/KNYC/cli/YYYY.json`)
holds exactly what `/json/cli.py` returns — and that endpoint **already
resolves to one settled record per station-day before this project ever sees
it**. For a corrected date, that means the raw cache only ever held whichever
transmission was current at fetch time (the correction, since it was issued
before this stage's first fetch). This was **not** a CLAUDE.md rule 5
violation — nothing was ever edited in place, the cache is a byte-faithful
copy of what the endpoint returned — but it was a real completeness gap: the
superseded transmission was nowhere in this project's raw layer, unlike stage
2's raw MOS cache, which holds both copies of a re-transmitted cycle directly
because that source endpoint exposes full transmission history itself.

**Closed, not just documented.** `src/wx/label/revisions.py` finds every
`-CCA`-flagged date, fetches *every* transmission of that bulletin from IEM's
separate AFOS text archive (`/api/1/nws/afos/list.json` +
`/api/1/nwstext/<product_id>`), and caches the full text of each one —
immutable, byte-faithful, same as every other raw file in this project — to
`data/raw/label/KNYC/cli/revisions/<local_day>.json`. All 3 known cases are
archived. This runs automatically on every `build_labels.py` invocation
(skipped under `--no-fetch`, same as the main backfill), is idempotent (a
cached date is never re-fetched), and is deliberately narrow: it only ever
touches the specific dates flagged by a correction suffix already present in
the main table, not a network scan of all 1,096 days looking for revisions
that were never observed.

### Derived table — the convention, stated explicitly

**`tmax_f` always carries whatever `/json/cli.py` resolves to at fetch
time — the latest transmission when more than one exists.** This is the same
"keep the later, corrected bulletin" convention stage 2 uses for
re-transmitted NBM cycles
([forecast_extraction.md](forecast_extraction.md#re-transmitted-cycles)) —
except here it isn't a choice this project's dedupe logic makes, it's forced
by the upstream endpoint having already resolved to one value before this
project's code runs at all. Worth naming the same caveat stage 2 named for
its convention: a corrected bulletin may not be what was actually available
at the moment a live system would have first seen it. For labels specifically
this matters less than it would for a forecast input, since a label is never
consumed before its day closes — but it is recorded here rather than left
implicit.

**"Latest wins" is confirmed by IEM's own ingest source code, not inferred
from 3 observed cases.** `/json/cli.py`'s SQL query
(`pylib/iemweb/json/cli.py` in
[akrherz/iem](https://github.com/akrherz/iem)) does a plain `SELECT ... FROM
cli_data WHERE station = :station ...` — one row per `(station, valid)` by
construction, which is only possible because of how that row got written.
The write path, in
[pyIEM's CLI product parser](https://github.com/akrherz/pyIEM/blob/main/src/pyiem/nws/products/cli.py)
(`sql_data()`, called from every `CLIProduct.sql()`, i.e. on every ingested
CLI product including corrections):

```python
cursor.execute(
    "SELECT product from cli_data where station = %s and valid = %s",
    (data["db_station"], data["cli_valid"]),
)
if cursor.rowcount == 1:
    row = cursor.fetchone()
    pid = row["product"]
    if pid is not None and prod.get_product_id() < pid:
        return  # an out-of-order/older transmission is silently rejected
    cursor.execute("DELETE from cli_data WHERE station = %s and valid = %s", ...)
# ... then INSERT the new transmission's data
```

Product ids are timestamp-prefixed (`YYYYMMDDHHMM-...`), so string comparison
is chronological comparison. This is a monotonic guarantee by construction: a
newly-ingested transmission for a given `(station, valid)` only replaces what
is stored if its product id is chronologically later than what's already
there; an out-of-order arrival is a silent no-op, never a regression. This
holds for any number of successive corrections (a `CCB` after a `CCA` would
follow the same rule), not just the single-correction case observed here.

**Still checked at runtime, not just cited.** `validate.report_revisions`
compares the actual `tmax_f` in every build against the latest archived
transmission's parsed `MAXIMUM`, for every `-CCA`-flagged date, on every run.
This is a tripwire, not a formality: it would catch this guarantee breaking
for a reason this project hasn't anticipated (an IEM-side change, a station
this doesn't hold for, a bug in `revisions.py` itself) without depending on
anyone re-reading IEM's source to notice.

## Run it

```bash
python scripts/build_labels.py                 # fill gaps, rebuild, validate, re-run the bias check
python scripts/build_labels.py --no-fetch       # rebuild from cache only, no network
python scripts/build_labels.py --force          # re-download every year
python scripts/build_labels.py --no-bias-rerun  # skip the stage 2 bias re-run
```

## Layout

| Path | Role |
|---|---|
| [config.yaml](../config.yaml) | `label:` block — CLI station id, endpoint |
| [src/wx/label/config.py](../src/wx/label/config.py) | YAML → frozen dataclasses, validated on load |
| [src/wx/label/year_chunks.py](../src/wx/label/year_chunks.py) | Date range → yearly request windows (CLI takes `year`, not `sts`/`ets`) |
| [src/wx/label/cli_client.py](../src/wx/label/cli_client.py) | Params + body validation, via the shared `wx/http.py` throttle/retry |
| [src/wx/label/cli_parse.py](../src/wx/label/cli_parse.py) | JSON text → the `results` list, unedited |
| [src/wx/label/cache.py](../src/wx/label/cache.py) | One JSON file per year on disk |
| [src/wx/label/fetch.py](../src/wx/label/fetch.py) | Backfill loop; decides what to skip |
| [src/wx/label/build.py](../src/wx/label/build.py) | Raw records → the labels table |
| [src/wx/label/validate.py](../src/wx/label/validate.py) | Printed coverage, integrity, day-boundary, revision, and bias-re-run report |
| [src/wx/label/cli_text.py](../src/wx/label/cli_text.py) | Narrow raw-bulletin-text parser (local day + `MAXIMUM`), used only for revision reconciliation |
| [src/wx/label/afos_text.py](../src/wx/label/afos_text.py) | Client for IEM's separate AFOS transmission-history archive |
| [src/wx/label/revisions.py](../src/wx/label/revisions.py) | Finds corrected bulletins, archives every transmission, reports whether the label changed |

Raw cache: `data/raw/label/KNYC/cli/<YYYY>.json` — 3 files. **Immutable.**
Revision archive: `data/raw/label/KNYC/cli/revisions/<local_day>.json` — 3
files, one per confirmed correction. **Immutable.**

### Why the raw layer is JSON, not parquet

Stages 1–2 cache raw pulls as parquet because their sources are CSV, which
maps cleanly onto one typed column per field. CLI's JSON does not: several
fields legitimately mix numbers with the sentinel strings `"M"` (missing) and
`"T"` (trace) in the *same* column across different days (e.g.
`precip_jun1` is `"M"` outside its season and a float inside it) — a shape
parquet cannot hold without lossy coercion on fields this stage does not even
use yet. Caching the literal response body keeps the raw layer a byte-faithful
copy of what the service returned, same spirit as stages 1–2's "nothing
dropped, nothing edited," just via a different file format because the source
shape is different. `--no-fetch` replays from these JSON files exactly like
stages 1–2 replay from their parquet.

## Output schema

`data/processed/KNYC_labels.parquet` — **1,094 rows**, keyed by `local_day`.

| Column | Meaning |
|---|---|
| `local_day` | The local **standard**-time calendar day this label covers |
| `station` | `KNYC` |
| `tmax_f` | **THE LABEL.** Official CLI daily maximum, °F, whole-degree, no conversion |
| `issue_time_utc` | UTC time the bulletin carrying this label was issued, parsed from `product` |
| `product` | The exact source bulletin id (`<issue-YYYYMMDDHHMM>-<WFO>-<AFOS>-<PIL>`), for traceability |

### What was left in raw, and why

Only the fields needed to identify and trust the label are promoted to the
derived table. Everything else CLI reports — low temp, precip, snow, wind,
sky cover, records and normals — is an **anticipated widening**, not a
judgement that it is unneeded: it is feature-shaped, and this stage's job is
the label, not features (explicitly out of scope this session, same as stage
2 leaving sky cover and wind in raw). Widening is a `cli_parse.parse_cli_json`
replay over the cached JSON away, at no network cost.

## Coverage

**1,094 of 1,096 requested days (99.82%)** carry a label — far above stage
1's 73.9% feature-series coverage, because this is a different archive with a
different (much lower) miss rate, not the same gaps re-measured.

| Year | Present | Expected | % |
|---|---|---|---|
| 2023 | 365 | 365 | 100.00 |
| 2024 | 366 | 366 | 100.00 |
| 2025 | 363 | 365 | 99.45 |

The only gap: **2025-06-02 and 2025-06-03** are absent from the IEM CLI
archive. Not a lag artifact (mid-year, nowhere near the archive's edge at
fetch time) — a genuine hole in that archive. Left absent, never filled, per
CLAUDE.md rule 7.

`tmax_f` range across all populated days: **19 .. 99 °F**, comfortably inside
the station's plausibility bounds (`qc.temp_min_f`/`temp_max_f`, −30/120 °F) —
checked, not assumed. Zero duplicate `local_day` values in the built table;
`build.build_labels` raises rather than silently deduping if this is ever not
true (Gate 0 found one settled record per day across every sampled year, and
the full table now confirms it, not just the sample).

## Day-boundary confirmation — no remapping applied

Unlike NBM's `txn` (stage 2), which needed an empirically-derived day-offset
mapping, CLI's own day **is already** the local-standard-time day this
project uses by definition — so `local_day` is taken directly from CLI's
`valid` field with no transformation. That claim is corroborated, not just
asserted, by checking every bulletin's issue time against the local-standard
midnight that closes the day it reports on:

```
hours after local_day's own local-standard-time midnight close:
  p1 1.27h   median 1.35h   p99 5.38h   max 31.67h
```

The median of 1.35h is a tight, physically sensible number — a report on
"yesterday" published a little after midnight — and confirms the day
boundary lines up with no adjustment needed.

**11 of 1,094 rows (1.0%) are timing outliers** (issued >2h early or >6h
late), left in the table and reported, not dropped:

```
2025-06-18  -8.47h  202506182032-KOKX-CDUS41-CLINYC
2025-11-13  -7.40h  202511132136-KOKX-CDUS41-CLINYC
2025-02-02  +6.52h  202502031131-KOKX-CDUS41-CLINYC-CCA -- CORRECTED/AMENDED bulletin (CCA)
2024-09-25  +7.53h  202409261232-KOKX-CDUS41-CLINYC
2025-06-30  +8.50h  202507011330-KOKX-CDUS41-CLINYC
2025-12-03  +9.35h  202512041421-KOKX-CDUS41-CLINYC
2023-08-21  +9.60h  202308221436-KOKX-CDUS41-CLINYC
2023-03-22  +10.40h  202303231524-KOKX-CDUS41-CLINYC
2025-01-19  +12.08h  202501201705-KOKX-CDUS41-CLINYC
2025-12-19  +12.28h  202512201717-KOKX-CDUS41-CLINYC
2024-09-24  +31.67h  202409261240-KOKX-CDUS41-CLINYC
```

Two things worth naming, neither acted on:

- **`2025-02-02` carries a `CCA` (corrected/amended) AFOS designator** — a
  real, observed instance of CLI being reissued. This is only one of **3**
  such corrections in the full table (the other two, `2024-11-08` and
  `2024-11-09`, were re-issued minutes later and so never showed up as
  *timing* outliers — they were only found by a systematic check of every
  `product` id's shape, not by scanning this outlier list). All 3 are now
  investigated, not just flagged: see
  [Revision handling](#revision-handling--cli-does-revise-and-heres-what-happens-when-it-does),
  which fetches and diffs every transmission and confirms the temperature
  label was unchanged in all 3 cases.
- The two negative-offset days and the `2024-09-24`/`2024-09-25` pair (a
  same-WFO-cycle 7.5h-vs-31.7h split) look like archive/transmission quirks
  rather than a definitional problem — the values themselves were not
  flagged as implausible by the integrity check. Left as-is, reported here so
  they are not silently invisible.

## The bias re-run — against real ground truth for the first time

Stage 2's forecast-bias comparison (`docs/forecast_extraction.md`) was
explicitly measured against stage 1's 30-minute bins and flagged as
provisional pending CLI. This is that provisioning being resolved — a
**measurement**, not a correction of either dataset.

56,591 forecast/CLI-label pairs (`txn` at 00Z vs `tmax_f` on the same
`local_day`).

| | Was (vs. stage 1 bins) | Now (vs. CLI) |
|---|---|---|
| Pooled bias | −0.69 °F | **−0.42 °F** |
| Pooled MAE | 3.45 °F | **3.35 °F** |
| April bias | −1.93 °F | **−1.01 °F** |
| June bias | +0.93 °F | **+1.44 °F** |
| Within ±2 °F | 51.5% | 52.2% |
| Within ±4 °F | 73.9% | 74.3% |

**Finding 1 — the pooled bias moved less-negative, exactly as the stage-2
caveat predicted.** That caveat said binning to 30 minutes can only *lower*
an observed max relative to the true peak, which biases a comparison against
it toward looking warm-forecast (more negative bias). Swapping in CLI's true
daily max moved the bias from −0.69 to −0.42 °F — smaller in magnitude, in
the predicted direction. This is a hypothesis confirmed by measurement, not a
new finding invented after the fact.

**Finding 2 — the flat-bias / tripling-MAE structure is, if anything,
sharper now.** Bias is effectively flat from lead day 1 (−0.40 °F) to day 11
(−0.41 °F, NBE) while MAE goes 1.83 → 5.52 °F — the same "systematic offset,
not forecast difficulty" signature as before, now measured with no binning
noise in the ground truth.

**Finding 3 — the seasonal sign flip persists, and did not shrink toward
zero.** April is still negative, June still positive — a genuine seasonal
bias, not a stage-1 binning artifact. The *magnitudes* moved in opposite
directions (April's shrank, June's grew), which the binning caveat alone does
not fully explain — binning should bias both months' comparisons the same
direction (toward more negative), yet June moved further positive. This
means whatever mechanism produces the seasonal flip is doing more than what
was hypothesized, and is worth another look whenever seasonal bias
correction is actually being designed. Not resolved here — flagged for that
future work.

Full lead-by-lead and month-by-month tables are printed by
`scripts/build_labels.py` on every run and are not reproduced in full here.

## Bearing on the open decisions — RESOLVED in session 5

> **Superseded.** (a), (b) and (c) were resolved at the session-5 gates; see
> [STATE.md](STATE.md#gate-outcomes--a-b-and-c-resolved-in-session-5) and
> [feature_engineering.md](feature_engineering.md#gate-outcomes). The note below
> is kept as the reasoning that was available at the time.

(a), (b), (c) in `STATE.md` are not touched by this stage and are not
resolved here. One fact from this session bears on how they should
eventually be weighed, noted without deciding anything:

- **The label side of the dataset is now ~100% complete (99.82%) regardless
  of how (a) and (c) land.** Those decisions are explicitly about
  **feature-side** coverage (the 30-minute observed series) — a day can now
  have a fully valid label with poor intraday feature coverage, which is
  exactly the scenario (c) exists to police. This session does not change
  what threshold (c) should be; it does mean the coverage argument for (a)
  (keeping 2023 despite lower feature coverage) no longer has to also carry
  the weight of label availability — 2023 has labels for all 365 days
  either way.

## Verified behaviors

Checked by running them this session, not assumed:

- **Idempotency** — a second run reports `fetched=0 refreshed=0 cached=3
  failed=0` and re-hits the network zero times.
- **No fabrication** — the 2 missing 2025 days are absent in the output, not
  filled; `build_labels` raises on any duplicate `local_day` rather than
  silently deduping.
- **Output integrity** — zero duplicate `local_day` values; `tmax_f` range
  (19–99 °F) inside the station's plausibility bounds.
- **Day boundary** — CLI's own day matches this project's local-standard-day
  convention with no remapping, confirmed on the full table (median bulletin
  issue time 1.35h after the day's own local-standard midnight close), not
  just the Gate 0 spot check.
- **Config-driven** — `label.cli.station_id` and `label.cli.pil` are explicit,
  never derived from `station.id`, same convention as `forecast.nbm.station_id`.
- **Revision handling** — 3 of 1,094 dates carry a corrected bulletin;
  `revisions.py` fetches and archives every transmission for each one
  (idempotent, `--no-fetch`-respecting, immutable raw output), and confirmed
  by diffing them that the temperature label was unchanged in all 3 cases.
