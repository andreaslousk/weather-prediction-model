"""Forecast features, for both target days, from one shared availability rule.

THE AVAILABILITY RULE -- read this before changing anything here.

A forecast run counts as available to a row only once **a later NBM cycle has
already fired**. That is the "previous completed cycle" policy, and it exists
to remove a real ambiguity rather than to be conservative for its own sake:
the archive records each run's CYCLE time (01/07/13/19Z), not the time its
bulletin was actually transmitted, and the bulletin lands some minutes later.
Testing `issue_time < cutoff` would hand a row a bulletin that had not been
sent yet at that instant; inventing a transmission lag would fabricate
precision the source does not give (CLAUDE.md rule 6).

"A later cycle has fired" needs no measurement and no invented constant. It is
read straight off the archive's own cycle sequence, so a MISSING cycle
correctly defers availability to the next one that actually exists rather than
to a nominal +6h that never happened.

Measured cost of the policy, `txn` against the CLI label: MAE 1.96 -> 2.03 degF
on the day-before framing (+0.067) and 1.82 -> 1.82 on the day-of framing
(-0.002), against a ~2 degF baseline. Effectively free.

TWO TARGETS, ONE RULE. Every row carries forecast features for its own local
day and for the next one, produced by the same function called twice. This is
not a union of two column sets (CLAUDE.md rule 8): both are the same fields
from the same product under the same availability rule, and both are populated
on essentially every row -- asserted on each build.

`txn` at 00Z on D+1 is local day D's maximum; stage 2 already resolved that
mapping into `target_local_day`, so this module takes it as given.
"""

from __future__ import annotations

import pandas as pd

from .config import MODEL_LEAD_BAND_HOURS, FeaturesConfig

CARRIED = {
    "txn": "txn_f",
    "xnd": "xnd_f",
    "tmp": "tmp_f",
    "tsd": "tsd_f",
    "dpt": "dpt_f",
    "dsd": "dsd_f",
}
REST_OF_DAY = {"tmp": "tmp_rest_max_f", "tsd": "tsd_rest_max_f"}


def completed_at(forecasts: pd.DataFrame, fcfg: FeaturesConfig) -> pd.Series:
    """Map each cycle time to the instant it counts as completed.

    That instant is the next cycle this product actually has in the archive.
    The final cycle has no successor and is therefore never available -- it is
    dropped rather than given an invented availability time.
    """
    cycles = pd.DatetimeIndex(
        sorted(forecasts.loc[forecasts["model"] == fcfg.forecast_model, "issue_time"].unique())
    )
    if len(cycles) < 2:
        raise ValueError(f"need at least two {fcfg.forecast_model} cycles to define availability")
    return pd.Series(cycles[1:], index=cycles[:-1], name="available_at")


def daily_max_forecasts(forecasts: pd.DataFrame, fcfg: FeaturesConfig) -> pd.DataFrame:
    """Rows of the chosen product that forecast a target day's maximum."""
    chosen = forecasts[
        (forecasts["model"] == fcfg.forecast_model) & (forecasts["txn_kind"] == "max")
    ]
    if chosen.empty:
        raise ValueError(
            f"no {fcfg.forecast_model} rows with txn_kind='max' in the forecasts table"
        )
    keep = ["issue_time", "target_time", "lead_hours", "target_local_day", *CARRIED]
    return chosen[keep].copy()


def hourly_forecasts(forecasts: pd.DataFrame, fcfg: FeaturesConfig) -> pd.DataFrame:
    """Rows of the chosen product carrying an hourly point temperature."""
    hourly = forecasts[
        (forecasts["model"] == fcfg.forecast_model) & forecasts["tmp"].notna()
    ]
    return hourly[["issue_time", "target_time", "target_local_day", "tmp", "tsd"]].copy()


def _available(frame: pd.DataFrame, completed: pd.Series) -> pd.DataFrame:
    out = frame.copy()
    out["available_at"] = out["issue_time"].map(completed)
    return out.dropna(subset=["available_at"]).sort_values("available_at")


def attach_daily_max(rows: pd.DataFrame, forecasts: pd.DataFrame, completed: pd.Series,
                     target_column: str, prefix: str, fcfg: FeaturesConfig) -> pd.DataFrame:
    """Newest COMPLETED run carrying a daily max for `target_column`'s day."""
    available = _available(daily_max_forecasts(forecasts, fcfg), completed)
    available = available.rename(columns=CARRIED)
    available = available.rename(columns={c: f"{prefix}_{c}" for c in CARRIED.values()})
    available = available.rename(columns={
        "issue_time": f"{prefix}_issue_time",
        "target_time": f"{prefix}_target_time",
        "lead_hours": f"{prefix}_lead_h",
    })

    left = rows.sort_values("cutoff")
    merged = pd.merge_asof(
        left, available.rename(columns={"target_local_day": target_column}),
        left_on="cutoff", right_on="available_at",
        by=target_column, direction="backward", allow_exact_matches=False,
    )
    merged[f"{prefix}_age_h"] = (
        merged["cutoff"] - merged[f"{prefix}_issue_time"]
    ) / pd.Timedelta("1h")
    return merged.drop(columns=["available_at"])


def attach_rest_of_day(rows: pd.DataFrame, forecasts: pd.DataFrame, completed: pd.Series,
                       target_column: str, prefix: str, fcfg: FeaturesConfig) -> pd.DataFrame:
    """Max forecast `tmp` over the part of the target day still ahead of the cutoff.

    NBS's `txn` for a day is available only at leads 17-71h, so the last run
    carrying one for day D is 07Z on D -- 2 AM local standard. After that the
    daily-max forecast is frozen for the rest of D. The hourly `tmp` fields run
    3-hourly from lead 5h and refresh every cycle, so this gives a forecast
    input that keeps moving. It is a DIFFERENT quantity from `txn` (a max of
    3-hourly point forecasts under-samples a true daily max) and is carried
    alongside it, never instead.

    Two asof joins, both anchored on the row's own cutoff: backward on
    availability for the freshest completed run, then forward on `target_time`
    for the first forecast hour still ahead, carrying a reverse cumulative max
    over that hour and every later one of the same day.
    """
    hourly = hourly_forecasts(forecasts, fcfg).sort_values(
        ["target_local_day", "issue_time", "target_time"])

    reversed_ = hourly.iloc[::-1]
    grouped = reversed_.groupby(["target_local_day", "issue_time"], sort=False)
    rest = hourly.copy()
    for source, name in REST_OF_DAY.items():
        rest[f"{prefix}_{name}"] = grouped[source].cummax().iloc[::-1]

    runs = _available(hourly[["target_local_day", "issue_time"]].drop_duplicates(), completed)
    left = pd.merge_asof(
        rows.sort_values("cutoff"),
        runs.rename(columns={"target_local_day": target_column,
                             "issue_time": f"{prefix}_rest_issue_time"}),
        left_on="cutoff", right_on="available_at",
        by=target_column, direction="backward", allow_exact_matches=False,
    ).drop(columns=["available_at"])

    rest = rest.rename(columns={"target_local_day": target_column,
                                "issue_time": f"{prefix}_rest_issue_time"})
    columns = [target_column, f"{prefix}_rest_issue_time", "target_time",
               *(f"{prefix}_{n}" for n in REST_OF_DAY.values())]
    merged = pd.merge_asof(
        left.sort_values("cutoff"), rest[columns].sort_values("target_time"),
        left_on="cutoff", right_on="target_time",
        by=[target_column, f"{prefix}_rest_issue_time"],
        direction="forward", allow_exact_matches=False,
    )
    return merged.rename(columns={"target_time": f"{prefix}_rest_first_target"})


def assert_lead_band(rows: pd.DataFrame, prefix: str, fcfg: FeaturesConfig) -> tuple[float, float]:
    """Confirm the chosen product spans every lead these rows need."""
    leads = rows[f"{prefix}_lead_h"].dropna()
    if leads.empty:
        raise AssertionError(f"no row matched a {prefix} forecast -- check the availability join")
    low, high = MODEL_LEAD_BAND_HOURS[fcfg.forecast_model]
    seen_low, seen_high = float(leads.min()), float(leads.max())
    if seen_low < low or seen_high > high:
        raise AssertionError(
            f"{fcfg.forecast_model} serves leads {low}-{high}h but {prefix} rows need "
            f"{seen_low:.0f}-{seen_high:.0f}h; carrying this product alone would leave "
            "structurally absent forecast columns."
        )
    if (leads <= 0).any():
        raise AssertionError(
            f"CLAUDE.md rule 6: a {prefix} forecast row has lead_hours <= 0."
        )
    return seen_low, seen_high
