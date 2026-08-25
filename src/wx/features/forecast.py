"""Forecast-side features: what NBM had said about day D, as of a cutoff.

THE FINDING THIS MODULE IS SHAPED AROUND (verified session 5, in-sample):

    NBM emits a `txn` MAXIMUM for local day D only from the (D-1) 13Z and 19Z
    runs and the D 01Z and 07Z runs. The 13Z and 19Z runs ON day D carry no
    txn-max for the day already underway -- their nearest txn-max is D+1, at
    lead 35h and 29h respectively.

So the freshest txn-max for day D is ALWAYS the 07Z run at lead 17h, whatever
the cutoff, and a day-of model gains nothing over a day-before model on `txn`.
What it does gain is the hourly `tmp` series, which the D 13Z run refreshes at
13/16/19 local standard time -- across the afternoon peak.

That is why this module selects twice: the freshest run that actually carries a
txn-max, and the freshest run overall for the hourly fields. Selecting once
would silently hand the day-of model a stale forecast and hide the difference.
`fc_txn_lead_hours` is emitted so the staleness is visible in the table.

THE SAME PATTERN GOVERNS THE PERIOD AGGREGATES. `p12` and `q12` describe the
twelve hours ENDING at their valid time, so a run issued at 13Z cannot supply
the period that began at 12Z -- measured, they are populated on 100% of txn-max
rows and on 1 of 1,096 day-of peak-hour rows. They are therefore read from the
txn-max row, not from the hourly block. Taking them from the hourly block was
tried first and produced a 99.9%-null column: exactly the structurally-null
field rule 8 exists to keep out of a table.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from ..config import Config
from .windows import before

# Hourly fields carried from the freshest pre-cutoff run. Every name here is in
# the NBS/NBE intersection (see wx.forecast.build.VALUE_COLUMNS) -- `vis`, `cig`
# and friends are NBS-only and stay out, per rule 8.
HOURLY_FIELDS = ("tmp", "dpt", "tsd", "dsd", "sky", "wsp", "gst", "sol")


def prepare(fc: pd.DataFrame, cfg: Config) -> pd.DataFrame:
    out = fc.copy()
    out["local_day"] = pd.to_datetime(out["target_local_day"])
    shifted = (out["target_time"] + pd.Timedelta(cfg.station.standard_offset))
    out["target_local_hour"] = shifted.dt.tz_localize(None).dt.hour
    return out


def _freshest(frame: pd.DataFrame) -> pd.DataFrame:
    """Keep only rows from the latest issue_time present for each local day."""
    if frame.empty:
        return frame
    newest = frame.groupby("local_day")["issue_time"].transform("max")
    return frame[frame.issue_time == newest]


def txn_max(fc: pd.DataFrame, cutoff: pd.Series, model: str) -> pd.DataFrame:
    """The freshest pre-cutoff txn MAXIMUM for each local day, from one NBM model.

    `txn_kind == "max"` already encodes the 00Z-valid convention keyed in stage
    2 (a txn valid at 00Z on D+1 is local day D's maximum); this does not
    re-derive it.
    """
    rows = fc[(fc.model == model) & (fc.txn_kind == "max") & fc.txn.notna()]
    rows = rows.merge(cutoff.rename("cutoff"), left_on="local_day",
                      right_index=True, how="inner")
    rows = _freshest(rows[before(rows.issue_time, rows.cutoff)])
    grouped = rows.groupby("local_day")
    suffix = model.lower()
    return pd.DataFrame({
        f"fc_txn_{suffix}": grouped["txn"].max(),
        f"fc_xnd_{suffix}": grouped["xnd"].max(),
        f"fc_txn_lead_hours_{suffix}": grouped["lead_hours"].min(),
        f"fc_txn_issue_{suffix}": grouped["issue_time"].max(),
        # p12/q12 ride along on this row rather than in the hourly peak block,
        # for the SAME structural reason the txn-max does -- see below. They are
        # 12-hour period aggregates valid at 00Z, so this row carries the
        # daytime period (12Z-00Z, i.e. 07-19 LST), and they are populated on
        # 100% of txn-max rows against ~0% of the day-of peak-hour rows.
        f"fc_p12_{suffix}": grouped["p12"].max(),
        f"fc_q12_{suffix}": grouped["q12"].max(),
    })


def txn_max_previous(fc: pd.DataFrame, cutoff: pd.Series, model: str) -> pd.Series:
    """The txn-max from the run BEFORE the freshest one, for a run-to-run delta.

    A forecast that has been revised upward between consecutive runs carries
    different information from a static one at the same level, and the delta is
    the cheapest way to express it.
    """
    rows = fc[(fc.model == model) & (fc.txn_kind == "max") & fc.txn.notna()]
    rows = rows.merge(cutoff.rename("cutoff"), left_on="local_day",
                      right_index=True, how="inner")
    rows = rows[before(rows.issue_time, rows.cutoff)].sort_values("issue_time")
    ranked = rows.groupby("local_day").tail(2).groupby("local_day").head(1)
    return ranked.set_index("local_day")["txn"].rename(f"fc_txn_prev_{model.lower()}")


def hourly_peak(fc: pd.DataFrame, cutoff: pd.Series, model: str,
                peak: tuple[int, int], from_hour: int) -> pd.DataFrame:
    """Aggregates of the freshest pre-cutoff run's hourly fields over the peak.

    `from_hour` clips the window to hours at or after the model's own cutoff, so
    the day-of model summarises only what is still ahead of it. An hour already
    past is not a forecast any more -- the observations cover it.
    """
    lo = max(peak[0], from_hour)
    rows = fc[(fc.model == model) & (fc.target_local_hour >= lo)
              & (fc.target_local_hour < peak[1])]
    rows = rows.merge(cutoff.rename("cutoff"), left_on="local_day",
                      right_index=True, how="inner")
    rows = _freshest(rows[before(rows.issue_time, rows.cutoff)])
    if rows.empty:
        return pd.DataFrame()
    grouped = rows.groupby("local_day")
    out = pd.DataFrame({
        "fc_peak_tmp_max": grouped["tmp"].max(),
        "fc_peak_tmp_mean": grouped["tmp"].mean(),
        "fc_peak_n_hours": grouped["tmp"].count(),
        "fc_peak_issue": grouped["issue_time"].max(),
        "fc_peak_lead_hours": grouped["lead_hours"].min(),
    })
    for field in HOURLY_FIELDS:
        if field == "tmp":
            continue
        out[f"fc_peak_{field}_mean"] = grouped[field].mean()
    out["fc_peak_sol_max"] = grouped["sol"].max()
    out["fc_peak_gst_max"] = grouped["gst"].max()

    # Wind direction is circular: averaging 350 and 10 degrees gives 180, which
    # is the opposite heading. Carried as its unit-vector components instead,
    # which average correctly and are what a model can actually use.
    radians = np.deg2rad(rows["wdr"])
    rows = rows.assign(_u=np.cos(radians), _v=np.sin(radians))
    out["fc_peak_wdr_cos"] = rows.groupby("local_day")["_u"].mean()
    out["fc_peak_wdr_sin"] = rows.groupby("local_day")["_v"].mean()
    return out
