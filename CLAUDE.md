# Standing rules

Rules only. The reasoning, measurements and stage history live in
[docs/STATE.md](docs/STATE.md), [docs/data_extraction.md](docs/data_extraction.md)
and [docs/forecast_extraction.md](docs/forecast_extraction.md). Read STATE.md
first every session; do not restate its findings here.

## 1. The hard label rule

**The daily-high label comes from the official NWS Daily Climate Report (CLI)
daily max. Nothing else.** Never take a label from a feature series — not
`tmpf_max`, not forecast `txn`, not a running max, not any aggregate of them.

`tmpf_max` and a running daily max **are** intended features. The ban is on
using them as a *target* — including temporarily, as a placeholder, or for a
smoke test.

**CLI extraction is not built.** If you need labels, that is its own gated
stage. Never substitute a feature series because nothing else is available.

## 2. Units

°F is canonical. Convert only at the derived layer, and only for a source that
is not natively °F (`F = C * 9/5 + 32`, full float precision). **Raw always
stores source-native units.**

## 3. Day boundary

A "day" is the local **standard**-time day, year round — never the IANA zone.
Config carries an explicit `standard_utc_offset_hours`, validated at load
against the IANA zone's January offset.

**Use `wx.dayboundary.local_standard_day`. Do not re-derive the arithmetic.**
The offset is negative (`-5`), and getting its sign backwards shifts every day
boundary by ten hours while still producing a plausible-looking table. Never
call `tz_convert(timezone)` to define a day boundary.

## 4. Causality

No row or feature may carry information from after its own timestamp. Bins are
left-closed for this reason. A feature that peeks forward invalidates every
backtest built on it.

## 5. The raw layer is immutable

Never edit anything under `data/raw/` in place. Every derivation must be
replayable from cache with `--no-fetch`, at no network cost. Changing a
parameter means re-deriving, never re-writing raw.

A raw path that never received a value because the source never exposed it
(e.g. stage 3's `revisions.py` adding transmission history at a new path) is a
completeness gap, not a rule-5 violation. Only editing the contents of an
existing raw file in place is. This pattern never deletes or replaces an
existing raw file — only adds to the layer, at new paths.

## 6. No reanalysis, ever

Forecast inputs are **archived as-issued forecasts only**. ERA5 and every other
reanalysis product is banned: they are built from observations taken after the
valid time, so training on them leaks the future.

Every forecast row records `issue_time`, `target_time` and `lead_hours`, and
`lead_hours` must be **positive**. If a source gives only coarse issue times,
record the resolution explicitly (`issue_time_exact`) rather than inventing
precision — do not use a source that gives none.

## 7. Never fabricate a value

QC nulls; it never interpolates. Nothing is ever filled, interpolated,
smoothed, substituted, or carried forward from a neighbour — not an observation
gap, not a missing forecast run, not a label. An absent value stays absent and
gets reported.

## 8. Intersection, not union

A derived table carries the intersection of what all its sources provide. A
union adds structurally-null columns where "this source never had this field"
is indistinguishable from "this value is missing."

## 9. Config-driven, explicit per entity

Every tunable lives in `config.yaml`. Per-entity values — station ids above all
— are **looked up and written down individually, never derived by a pattern
rule**. A missing per-entity value is a load-time error, never a guess.

## 10. Scope

- One stage per session. Start from STATE.md, not from chat memory; finish by
  updating STATE.md so the next session can start cold too.
- Every archive here is a **training source**. No real-time path exists; do not
  wire one to a lagged archive.
- KNYC only, until widening is a deliberate decision.
- Run everything in the `machine_learning` conda env.
- `scripts/inspect_views.py` renders inspection views of what the project has
  built. It is read-only with respect to `data/` and writes PNGs to the ignored
  `inspect_out/`. **Each stage adds views for what it produced**, or the tool
  drifts away from the stages it inspects. `--list` shows what exists.
- Every session ends by hand-updating STATE.md's opening "written at the close
  of session N" line. No tooling generates this — it is a manual checklist
  item, not automatic.

### PR conventions

- Stage PRs: `Stage N: <what it produces>`.
- Non-stage PRs: `Chore: <what it does>`.
- Required body sections: what was built and why · gate outcomes (decision +
  why alternatives were rejected) · coverage/verification numbers · explicit
  (a)/(b)/(c) touch check.

## 11. Gate discipline — show, propose, WAIT

Before **any** of: dropping rows or fields, choosing a threshold, deciding how
to handle missing data, picking a data source, or making a major design or
library choice — print the evidence, state a proposal with its trade-off, and
**stop for confirmation**.

**Do not proceed past a gate on the assumption approval will come later.** If
no one is available to confirm, stop there and write the proposal into your
output — do all the work that does not depend on the answer, and leave the
gated part undone. Do not resolve these in passing while doing something else.

**Every gate response states:** what changed · what was confirmed this
session versus carried in as assumption · what's still open/unresolved ·
explicit open-decision touch check (yes/no, how) against whatever STATE.md
currently lists as open.

**Confirmed, not assumed:** tag every non-trivial claim in a gate response or
doc `verified-this-session` or `carried-in-unverified`.

## 12. The open decisions stay open

**(a), (b) and (c) were resolved at the session-5 gates** — see STATE.md's
[gate outcomes](docs/STATE.md#gate-outcomes--a-b-and-c-resolved-in-session-5).
They are closed; do not reopen them in passing either.

The rule they existed to enforce is not closed, and now applies to STATE.md's
**"what is still open after stage 4"** list: those items are not
recommendations awaiting implementation. An analysis cut made for one report
does not answer them and must not be promoted into the project's answer.
Resolve them deliberately, against the model actually chosen, or leave them
open.

Two specifics carried over from how (a)/(b)/(c) were closed:

- `coverage_ok` is **emitted, not applied**. The build drops no row on it.
  Whether training filters, weights, or just reads it is still open.
- (a)'s "no sample weighting" was a decision about the *feature stage*, not a
  ban on ever weighting.
