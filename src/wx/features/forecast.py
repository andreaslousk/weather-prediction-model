"""Forecast features: the freshest as-issued NBM forecast for the target day.

For each row, the forecast the model would actually have had in hand at its
own cutoff -- the latest run ISSUED before the cutoff that carries a `txn`
maximum for the target local-standard day.

Three things this deliberately does not do:

  * It never selects on `target_time`. A forecast's target is by construction
    in the future of its issue (CLAUDE.md rule 6 asserts lead > 0), so
    filtering on the target rather than the issue would admit runs that had
    not happened yet -- the exact leak rule 4 exists to stop.
  * It never fills a missing run from a neighbour. Four cycles per model are
    absent from the archive; where one is, the row simply carries the older
    run and says so in `fcst_age_h` (CLAUDE.md rule 7).
  * It carries ONE product, not a union of NBS and NBE (CLAUDE.md rule 8).
    NBE begins at lead 17h, so on any day-of cutoff after mid-morning it has
    no forecast for that day at all -- a structurally absent column, not a
    missing value, and the two are indistinguishable once both are null.

`txn` at 00Z on D+1 is local day D's maximum; stage 2 already resolved that
mapping into `target_local_day`, so this module takes it as given rather than
re-deriving it (docs/forecast_extraction.md).
"""

from __future__ import annotations

import pandas as pd

from .availability import visible_forecasts
from .config import MODEL_LEAD_BAND_HOURS, FeaturesConfig

CARRIED = {
    "txn": "fcst_txn_f",
    "xnd": "fcst_xnd_f",
    "tmp": "fcst_tmp_f",
    "tsd": "fcst_tsd_f",
    "dpt": "fcst_dpt_f",
    "dsd": "fcst_dsd_f",
}


def daily_max_forecasts(forecasts: pd.DataFrame, fcfg: FeaturesConfig) -> pd.DataFrame:
    """Rows of the chosen product that forecast a target day's maximum."""
    chosen = forecasts[
        (forecasts["model"] == fcfg.forecast_model) & (forecasts["txn_kind"] == "max")
    ]
    if chosen.empty:
        raise ValueError(
            f"no {fcfg.forecast_model} rows with txn_kind='max' in the forecasts "
            "table -- stage 2 output looks wrong for this stage's needs"
        )
    keep = ["issue_time", "target_time", "lead_hours", "target_local_day", *CARRIED]
    return chosen[keep].sort_values(["target_local_day", "issue_time"]).reset_index(drop=True)


def attach(rows: pd.DataFrame, forecasts: pd.DataFrame, fcfg: FeaturesConfig) -> pd.DataFrame:
    """Latest run issued before each row's cutoff, for that row's target day.

    Done as one sorted `merge_asof` per target day rather than a per-row scan:
    both sides are sorted by issue/cutoff within the group, so "backward"
    means "the newest run that had already been issued".
    """
    available = daily_max_forecasts(forecasts, fcfg)
    left = rows.sort_values("cutoff").copy()
    left["_issue_bound"] = left["cutoff"] - pd.Timedelta(hours=fcfg.min_forecast_age_hours)

    merged = pd.merge_asof(
        left,
        available.rename(columns=CARRIED).sort_values("issue_time"),
        left_on="_issue_bound",
        right_on="issue_time",
        by="target_local_day",
        direction="backward",
        allow_exact_matches=False,
    )
    merged = merged.rename(columns={
        "issue_time": "fcst_issue_time",
        "target_time": "fcst_target_time",
        "lead_hours": "fcst_lead_h",
    })
    merged["fcst_age_h"] = (
        merged["cutoff"] - merged["fcst_issue_time"]
    ) / pd.Timedelta("1h")
    return merged.drop(columns=["_issue_bound"])


def assert_lead_band(rows: pd.DataFrame, fcfg: FeaturesConfig) -> tuple[float, float]:
    """Confirm the chosen product actually spans every lead these rows need.

    This is the evidence for carrying one product instead of two: if the
    observed lead range sits inside the product's published band, no row is
    reaching for a forecast the product never made, so no column is
    structurally absent (CLAUDE.md rule 8).
    """
    leads = rows["fcst_lead_h"].dropna()
    if leads.empty:
        raise AssertionError("no row matched a forecast -- check the issue-time join")
    low, high = MODEL_LEAD_BAND_HOURS[fcfg.forecast_model]
    observed_low, observed_high = float(leads.min()), float(leads.max())
    if observed_low < low or observed_high > high:
        raise AssertionError(
            f"{fcfg.forecast_model} serves leads {low}-{high}h but rows need "
            f"{observed_low:.0f}-{observed_high:.0f}h. Carrying this product alone "
            "would leave structurally absent forecast columns."
        )
    if (leads <= 0).any():
        raise AssertionError(
            "CLAUDE.md rule 6: a forecast row has lead_hours <= 0, i.e. it was "
            "issued at or after the time it forecasts."
        )
    return observed_low, observed_high


# ---------------------------------------------------------------------------
# The rest-of-day forecast, and why the day-of model needs it.
#
# NBS's `txn` maximum for local day D bottoms out at lead 17h: the last run
# that carries one is 07Z on D, which is 2 AM local standard time. VERIFIED on
# the archive -- txn leads for a target day are exactly 17, 23, 29 ... 71h.
# So for every day-of cutoff after 2 AM the daily-max forecast is FROZEN, and
# by late evening it is 21h stale.
#
# The hourly `tmp` forecasts do not have that problem: they run 3-hourly from
# lead 5h and refresh on all four cycles. Taking the max of `tmp` over the part
# of day D still in the future at the cutoff gives the day-of model a forecast
# input that actually updates during the day, from the same product and the
# same already-derived stage 2 columns -- no new source, no union.
#
# It is a DIFFERENT quantity from `txn` (a max of 3-hourly point forecasts
# under-samples a true daily max) and is carried alongside it, not instead.
# ---------------------------------------------------------------------------

REST_OF_DAY = {"tmp": "fcst_tmp_rest_max_f", "tsd": "fcst_tsd_rest_max_f"}


def _hourly_forecasts(forecasts: pd.DataFrame, fcfg: FeaturesConfig) -> pd.DataFrame:
    hourly = forecasts[
        (forecasts["model"] == fcfg.forecast_model) & forecasts["tmp"].notna()
    ]
    keep = ["issue_time", "target_time", "target_local_day", "tmp", "tsd"]
    return hourly[keep].sort_values(["target_local_day", "issue_time", "target_time"])


def attach_rest_of_day(rows: pd.DataFrame, forecasts: pd.DataFrame,
                       fcfg: FeaturesConfig) -> pd.DataFrame:
    """Max forecast `tmp` over the part of the target day still ahead.

    Two backward/forward asof joins rather than a per-row scan:
      1. backward on `issue_time` -- the freshest run available at the cutoff
         that says anything about the target day at all;
      2. forward on `target_time`, within that run -- the first valid hour
         STILL IN THE FUTURE at the cutoff, carrying a reverse cumulative max
         over that hour and every later one of the same day.

    Both directions are anchored on the row's own cutoff, so the result can
    only ever summarise forecast hours the row is entitled to see.
    """
    hourly = _hourly_forecasts(forecasts, fcfg)

    # Reverse cumulative max within (target day, run): "the highest tmp this
    # run forecasts for this day from this hour onward".
    reversed_ = hourly.iloc[::-1]
    grouped = reversed_.groupby(["target_local_day", "issue_time"], sort=False)
    rest = hourly.copy()
    for source, name in REST_OF_DAY.items():
        rest[name] = grouped[source].cummax().iloc[::-1]

    left = rows.sort_values("cutoff").copy()
    left["_issue_bound"] = left["cutoff"] - pd.Timedelta(hours=fcfg.min_forecast_age_hours)

    runs = (hourly[["target_local_day", "issue_time"]].drop_duplicates()
            .sort_values("issue_time"))
    left = pd.merge_asof(left, runs.rename(columns={"issue_time": "rest_issue_time"}),
                         left_on="_issue_bound", right_on="rest_issue_time",
                         by="target_local_day", direction="backward",
                         allow_exact_matches=False)

    rest = rest.rename(columns={"issue_time": "rest_issue_time"}).sort_values("target_time")
    left = left.sort_values("cutoff")
    merged = pd.merge_asof(
        left,
        rest[["rest_issue_time", "target_local_day", "target_time", *REST_OF_DAY.values()]],
        left_on="cutoff", right_on="target_time",
        by=["target_local_day", "rest_issue_time"],
        direction="forward", allow_exact_matches=False,
    )
    merged = merged.rename(columns={"target_time": "fcst_rest_first_target"})
    merged["fcst_rest_age_h"] = (
        merged["cutoff"] - merged["rest_issue_time"]
    ) / pd.Timedelta("1h")
    return merged.rename(columns={"rest_issue_time": "fcst_rest_issue_time"}).drop(
        columns=["_issue_bound"])
