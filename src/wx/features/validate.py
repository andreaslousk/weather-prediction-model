"""Causality self-checks and the stage's coverage report.

THE CHECKS THAT MATTER ARE THE FIRST FOUR, and they are assertions, not prints:
a feature table that peeks past its cutoff invalidates every backtest built on
it, and unlike a coverage number, nobody would notice by reading the output.
Each one is checked against the SOURCE tables rather than against the feature
table's own columns, so a bug in the build cannot vouch for itself.

`check_target_not_knowable` is the one worth reading twice. Day D's own CLI
bulletin is transmitted after the local midnight that CLOSES day D -- which is
after the day-of model's noon cutoff on day D and long after the day-before
model's. If that ever stopped being true, the target would be readable at
prediction time and every metric downstream would be meaningless while looking
excellent.
"""

from __future__ import annotations

import pandas as pd

from ..config import Config
from ..dayboundary import local_standard_day
from .config import FeatureConfig
from .windows import DAY_BEFORE, before


class CausalityError(AssertionError):
    """A feature carried information from at or after its own cutoff."""


def check_forecast_issue_times(frame: pd.DataFrame) -> list[str]:
    """Every forecast that reached a row was issued strictly before its cutoff."""
    notes = []
    for column in [c for c in frame.columns if c.endswith("_issue")
                   or c.startswith("fc_txn_issue_")]:
        used = frame[frame[column].notna()]
        late = used[~before(used[column], used["cutoff_utc"])]
        if len(late):
            raise CausalityError(
                f"{column}: {len(late)} row(s) used a forecast issued at or "
                f"after the cutoff, e.g. {late.iloc[0]['local_day'].date()} "
                f"(issued {late.iloc[0][column]}, cutoff {late.iloc[0]['cutoff_utc']})"
            )
        notes.append(f"  {column:26s}: {len(used):,} rows, all issued before cutoff")
    return notes


def check_target_not_knowable(frame: pd.DataFrame) -> str:
    """Day D's own CLI bulletin must post-date the cutoff, or the target leaks."""
    used = frame[frame["label_issue_time_utc"].notna()]
    early = used[used["label_issue_time_utc"] <= used["cutoff_utc"]]
    if len(early):
        raise CausalityError(
            f"{len(early)} row(s) have their OWN label transmitted at or before "
            f"the cutoff -- the target is knowable at prediction time, e.g. "
            f"{early.iloc[0]['local_day'].date()}"
        )
    margin = (used["label_issue_time_utc"] - used["cutoff_utc"]).dt.total_seconds() / 3600
    return (f"  target bulletin posts the cutoff by {margin.min():.2f}h at the "
            f"tightest (median {margin.median():.2f}h) on {len(used):,} rows")


def check_previous_label(frame: pd.DataFrame, labels: pd.DataFrame) -> str:
    """`prev1_label_available` agrees with the bulletins' real issue times."""
    indexed = labels.set_index("local_day")["issue_time_utc"]
    issued = indexed.reindex(frame["local_day"] - pd.Timedelta(days=1))
    issued.index = frame.index
    expected = issued.notna() & (issued < frame["cutoff_utc"])
    if not expected.equals(frame["prev1_label_available"]):
        raise CausalityError(
            f"prev1_label_available disagrees with the archived bulletin issue "
            f"times on {int((expected != frame['prev1_label_available']).sum())} row(s)"
        )
    leaked = frame[frame["prev1_label_tmax_f"].notna() & ~frame["prev1_label_available"]]
    if len(leaked):
        raise CausalityError(
            f"{len(leaked)} row(s) carry a previous-day label that was not yet "
            f"transmitted at the cutoff"
        )
    n = int(frame["prev1_label_available"].sum())
    return (f"  prev-day CLI label in hand at cutoff on {n:,} of {len(frame):,} rows "
            f"({n / len(frame):.1%})")


def _differs(left: pd.Series, right: pd.Series) -> pd.Series:
    """Element-wise inequality that treats two nulls as equal.

    A plain `!=` reports NaN != NaN as a difference, which would flag every day
    with no observations at all as a causality violation -- a false alarm loud
    enough to train someone to ignore the check.
    """
    both_null = left.isna() & right.isna()
    return (left.round(6) != right.round(6)) & ~both_null


def check_observed_window(frame: pd.DataFrame, obs: pd.DataFrame, cfg: Config,
                          model: str, fcfg: FeatureConfig) -> list[str]:
    """Recompute an observed aggregate from source under an explicit cutoff filter.

    Two different assertions, because the two models mean different things by a
    correct window:

      * BOTH -- the built column must equal a recomputation that filters the raw
        bins on `timestamp_utc < cutoff`. This is what catches a build that read
        past its horizon.
      * DAY-BEFORE -- filtering must change nothing, because day D-1 closes at
        exactly this model's cutoff and bins are left-closed. If it changed
        something, the window would be reaching into day D.
      * DAY-OF -- filtering must change something, on many days. The afternoon of
        day D is deliberately excluded, so a build that quietly used the whole
        day would produce a column identical to the unfiltered one. This is the
        canary for the cutoff silently not being applied at all.
    """
    work = obs.copy()
    work["local_day"] = local_standard_day(work["timestamp_utc"], cfg.station)
    cut = frame.set_index("local_day")["cutoff_utc"]

    if model == DAY_BEFORE:
        column, source_day = "lag1_tmax", frame["local_day"] - pd.Timedelta(days=1)
    else:
        column, source_day = "today_tmax", frame["local_day"]
    if column not in frame.columns:
        return [f"  {column}: not present in this table (nothing to re-check)"]

    wanted = pd.DataFrame({"target_day": frame["local_day"], "source_day": source_day})
    merged = work.merge(wanted, left_on="local_day", right_on="source_day")
    merged = merged.merge(cut.rename("cutoff"), left_on="target_day",
                          right_index=True, how="left")
    causal = merged[before(merged["timestamp_utc"], merged["cutoff"])]

    full = merged.groupby("target_day")["tmpf_max"].max()
    filtered = causal.groupby("target_day")["tmpf_max"].max()

    built = frame.set_index("local_day")[column].reindex(filtered.index)
    mismatch = int(_differs(built, filtered).sum())
    if mismatch:
        raise CausalityError(
            f"{model}/{column}: the built column differs from a recomputation "
            f"filtered on '< cutoff' on {mismatch} of {len(filtered)} day(s)"
        )

    changed = int(_differs(full.reindex(filtered.index), filtered).sum())
    lines = [f"  {column}: equals an independent '< cutoff' recomputation from "
             f"source on all {len(filtered):,} days"]
    if model == DAY_BEFORE:
        if changed:
            raise CausalityError(
                f"{model}/{column}: {changed} day(s) change when bins at or after "
                f"the cutoff are excluded -- the D-1 window reaches into day D"
            )
        lines.append("    and is unchanged by that filter, confirming day D-1 "
                     "closes strictly before this model's cutoff")
    else:
        if not changed:
            raise CausalityError(
                f"{model}/{column}: filtering on '< cutoff' changed nothing on any "
                f"day. The intraday cutoff is not biting -- the column looks like "
                f"a whole-day aggregate, which would leak the afternoon."
            )
        lines.append(f"    and differs from the UNFILTERED whole-day aggregate on "
                     f"{changed:,} days, confirming the {fcfg.day_of_cutoff_local_hour:02d} "
                     f"LST cutoff is actually applied")
    return lines


def check_no_day_of_columns(frame: pd.DataFrame, model: str) -> str:
    """The day-before table must carry no same-day observed column at all."""
    if model != DAY_BEFORE:
        return "  (day-of table: same-day columns are expected)"
    leaked = [c for c in frame.columns if c.startswith("today_")]
    if leaked:
        raise CausalityError(
            f"day-before table carries same-day observed columns {leaked} -- "
            f"day D contributes nothing to this model by construction"
        )
    return "  day-before table carries no `today_*` column, as required"


def check_no_fabrication(frame: pd.DataFrame) -> list[str]:
    """Report nulls. Their presence is correct; their absence would be suspicious."""
    counts = frame.isna().sum()
    filled = counts[counts > 0].sort_values(ascending=False)
    lines = [f"  {len(filled)} of {frame.shape[1]} columns carry at least one null "
             f"(nothing is filled, interpolated or carried forward)"]
    for name, n in filled.head(6).items():
        lines.append(f"    {name:28s} {n:5,} null ({n / len(frame):.1%})")
    return lines


def coverage_report(frame: pd.DataFrame, fcfg: FeatureConfig) -> list[str]:
    year = frame["local_day"].dt.year
    lines = [f"  gate (c) threshold: coverage_frac >= {fcfg.min_coverage_frac} "
             f"(NOT applied here -- emitted as `coverage_ok`)"]
    ok = frame.groupby(year)["coverage_ok"].agg(["sum", "size"])
    for y, row in ok.iterrows():
        lines.append(f"    {y}: coverage_ok on {int(row['sum']):3d} of {int(row['size'])} days "
                     f"({row['sum'] / row['size']:.1%})")
    both = frame["coverage_ok"] & frame["tmax_f"].notna()
    lines.append(f"    trainable rows (coverage_ok AND a CLI label): "
                 f"{int(both.sum()):,} of {len(frame):,}")
    return lines


def run_all(frame: pd.DataFrame, obs: pd.DataFrame, labels: pd.DataFrame,
            cfg: Config, fcfg: FeatureConfig, model: str) -> None:
    print(f"\n=== {model}: causality ===")
    print(check_no_day_of_columns(frame, model))
    for line in check_observed_window(frame, obs, cfg, model, fcfg):
        print(line)
    for line in check_forecast_issue_times(frame):
        print(line)
    print(check_target_not_knowable(frame))
    print(check_previous_label(frame, labels))
    print(f"\n=== {model}: coverage ===")
    for line in coverage_report(frame, fcfg):
        print(line)
    print(f"\n=== {model}: no fabrication ===")
    for line in check_no_fabrication(frame):
        print(line)
