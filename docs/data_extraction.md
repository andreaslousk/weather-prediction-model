# Stage 1 — Data extraction

Pulls historical 1-minute ASOS observations for Central Park from the Iowa
Environmental Mesonet archive and resamples them to a clean 30-minute series.
This is the **training source** for a later intraday daily-high model. There is
no real-time path here, and nothing in this stage models anything.

## Run it

```bash
python scripts/build_dataset.py              # fill cache gaps, rebuild, validate
python scripts/build_dataset.py --no-fetch   # rebuild from cache only, no network
python scripts/build_dataset.py --force      # re-download every month
```

Requires `pandas`, `requests`, `pyarrow`, `PyYAML`, `matplotlib` (all present in
the `machine_learning` conda env).

## The endpoint

```
https://mesonet.agron.iastate.edu/cgi-bin/request/asos1min.py
    ?station=NYC&vars=tmpf&vars=dwpf&vars=sknt&vars=pres1
    &sts=2024-06-01T00:00Z&ets=2024-07-01T00:00Z
    &sample=1min&what=download&tz=UTC&gis=no&delim=comma
```

It returns CSV in the response body — this is the data service, not the HTML
form, so nothing is scraped.

**The station id is `NYC`, not `KNYC`** — passing `KNYC` returns
`Unknown station provided`.

This is handled as an explicit per-station value, **not** a derivation rule.
`config.yaml` carries both `id: KNYC` (our label) and `network_id: NYC` (what
the service indexes), and nothing in the code converts one into the other:

```yaml
station:
  id: KNYC
  network_id: NYC
```

The mapping looks like "drop the leading K", and it is deliberately not
implemented that way. That convention is not guaranteed to hold for stations
added later, and a blanket strip fails badly when it breaks — either an
`Unknown station provided` error, or silently a *valid id for the wrong
station*. **Adding a station means looking its 1-minute id up
([station list](https://mesonet.agron.iastate.edu/request/asos/1min.phtml)) and
writing it down.** Omitting `network_id` is a load-time error, not a guess.

## Layout

| Path | Role |
|---|---|
| [config.yaml](../config.yaml) | Every tunable: station, tz, range, paths, retries, QC thresholds |
| [src/wx/config.py](../src/wx/config.py) | YAML → frozen dataclasses, validated on load |
| [src/wx/chunks.py](../src/wx/chunks.py) | Date range → monthly request windows |
| [src/wx/iem_client.py](../src/wx/iem_client.py) | HTTP, throttle, retry with backoff |
| [src/wx/parse.py](../src/wx/parse.py) | CSV text → typed frame (no edits to values) |
| [src/wx/cache.py](../src/wx/cache.py) | One parquet per month on disk |
| [src/wx/fetch.py](../src/wx/fetch.py) | Backfill loop; decides what to skip |
| [src/wx/qc.py](../src/wx/qc.py) | Dupes, ordering, range bounds, spike filter |
| [src/wx/resample.py](../src/wx/resample.py) | 1-minute → 30-minute aggregation |
| [src/wx/validate.py](../src/wx/validate.py) | Printed coverage / gap report |
| [src/wx/plot.py](../src/wx/plot.py) | Sample-week PNG |

Outputs (git-ignored):

- `data/raw/NYC/1min/YYYY-MM.parquet` — raw monthly pulls
- `data/processed/NYC_30min.parquet` — the deliverable
- `data/processed/NYC_sample_week.png` — validation chart

## Output schema

Keyed by `timestamp_utc`, one row per 30-minute bin.

| Column | Meaning |
|---|---|
| `timestamp_utc` | Bin start. Left-labelled, left-closed: `14:00Z` covers `[14:00, 14:30)` |
| `tmpf_mean` | Mean temperature over the bin, °F |
| `tmpf_max` | **Max single minute in the bin, °F** |
| `n_obs` | Valid 1-minute temperatures in the bin, 0–30 |
| `dwpf_mean`, `sknt_mean`, `pres1_mean` | Bin means of dewpoint, wind, pressure |

`tmpf_max` is the one that matters — the downstream feature is a running daily
max, and a bin mean systematically under-reports the true peak.

Bins are left-closed so a row carries no information from after its own
timestamp. That keeps the series causal for forecasting.

## Assumptions

1. **UTC everywhere internally.** The station's local timezone
   (`America/New_York`) is recorded in config but used for no math in this
   stage. It exists because "daily high" is a local-calendar-day concept the
   modeling stage will need — including the DST-shifted days.
2. **The archive lags real time by 18–36h.** Verified: the newest row at build
   time was ~30h old. A month whose end falls within `date_range.lag_days` is
   re-fetched every run instead of being trusted as complete.
3. **Cache is the source of truth.** A complete month on disk is never
   re-requested. Re-running fills only gaps, so an interrupted backfill resumes.
4. **QC nulls, never interpolates.** A suspect reading becomes NaN. Filling it
   would fabricate a value that could become a daily max.
5. **Spike detection is a centered rolling median** (11 minutes, ±8 °F). Real
   air temperature moves smoothly minute to minute, so a large deviation from
   its immediate neighbours is instrument noise. This is applied on a complete
   minute grid, so the window is 11 real minutes even across gaps.
   **The threshold is intentionally loose — see below.**
6. **Bins with fewer than 5 valid minutes are nulled**, with `n_obs` retained so
   the thinness stays visible rather than silently becoming a confident-looking
   number.
7. **Only `tmpf` is quality-controlled.** Dewpoint, wind and pressure come
   through parsed but unfiltered; they are carried for later use, not used here.

## Why the spike threshold is loose (deliberate)

The ±8 °F / 11-minute filter nulled **111 readings out of 1.15M** — about
0.01%. That is under-filtering, and it is the intended setting, not an
oversight or a value nobody got around to tuning.

The reason is the target. We are building toward a **daily-max** model, and the
most extreme readings of the day are precisely the quantity being modeled. An
aggressive spike filter attacks exactly the observations that matter most: a
genuine sharp afternoon peak and an instrument glitch look similar to a local
outlier test, and deleting the real one silently lowers the very peak we are
trying to predict. Under-filtering keeps some noise; over-filtering destroys
signal that cannot be recovered downstream. Those errors are not symmetric.

This is acceptable **because labels will anchor to the official CLI daily max,
not to the max of this series** (see the downstream rule in
[STATE.md](STATE.md)). This series is a feature source. A stray high bin costs
some feature noise; it cannot corrupt the label, because the label does not
come from here.

**Revisit only if the model later shows sensitivity to outlier bins** — e.g.
residuals concentrating on days with a single anomalous 30-minute max. At that
point tighten `qc.spike_threshold_f` in [config.yaml](../config.yaml) and
rebuild from the raw cache with `--no-fetch`; the raw layer is immutable, so no
re-download is needed and no history is lost.

## Coverage — read this before modeling

The build requested 2023-01-01 → 2025-12-31; the last populated bin is
2025-12-30 15:30 UTC (the archive returns nothing after that point). It produced
**52,534 bins, of which 73.9%
carry a temperature.** That is a property of the upstream archive, not of this
pipeline:

- **2023-11 is entirely absent** — the endpoint returns a bare header for that
  month. The standard hourly METAR service *does* have data for those days, so
  the station was reporting; the 1-minute archive simply lacks it.
- **That gap is wider than one month, and it is the longest in the series.**
  Measured in session 5: the last populated bin before it is **2023-10-30
  11:30** local standard and the first after it is **2023-12-21 00:30** — a
  continuous **51 days 13 hours**, taking the last two days of October and the
  first twenty of December along with all of November. An earlier version of
  this document attributed the 51.5-day figure to "2025-02-20 → 2025-03-03
  region and similar"; that was wrong, and the two statements were describing
  the same gap without either saying so. Session 5 also confirmed the gap is
  the archive's, not this pipeline's: NCEI's own ASOS one-minute file for KNYC
  resumes at **2023-12-21 00:32** local standard, the same instant this series
  does, and NCEI holds nothing for 2023-11 or 2023-12-01..20 either. See
  [STATE.md](STATE.md) — decision (b).
- **2023 is the worst year at 60.1% coverage**, vs 82.3% for 2024 and 79.3% for
  2025. 2023-06 returns rows whose temperature field is null (11,466 valid of
  32,870 rows).
- 439 gaps total; median 7h, 87 longer than 12h, longest **51.5 days**
  (2023-10-30 → 2023-12-21, above).

The reassuring part: **missingness is uniform across the UTC hour**, 72–76% in
every hour of the day. The gaps are not concentrated in the afternoon, so they
do not systematically hide daily peaks — they cost sample size rather than
biasing the target.

### Two coverage denominators — do not quote them interchangeably

The build prints **two** coverage percentages. They are both correct and they
measure different things, so quoting one as "the" coverage will eventually
contradict the other:

| Number | Where | Denominator |
|---|---|---|
| **73.2% of grid** | QC report | Every minute between the **first and last observation actually returned**. If the archive is short at either end, the grid shrinks with it |
| **73.89% of bins** | Resampled-series report | Every 30-minute bin the series holds |
| **`pct_missing` per month** | Coverage-by-month table | What a **complete calendar month would hold** (`days_in_month × bins_per_day`), so it counts bins absent from the frame *and* bins present but null |

The monthly denominator is the strict one and the right one for decisions (a)
and (c). It is derived from `resample.bin` rather than hardcoded, so changing
the bin size cannot silently produce wrong coverage numbers.

**Nothing was done about this.** No gap was filled, interpolated, or
substituted, and the date range was not narrowed. Raising the coverage number
depends on modeling decisions that have not been made yet, and every available
route trades something real. The choices are recorded as open decisions in
[STATE.md](STATE.md) — they belong to the modeling session, not to extraction.

## Timestamp resolution

Cached raw, parsed frames and `parse.empty_frame` all use
`datetime64[us, UTC]` — microsecond resolution, which is what pandas 3 produces
from `to_datetime(..., utc=True)`. `empty_frame` is only reachable when zero
months are cached, but it declares the same dtype anyway so the two can never
disagree on concat.
