#!/usr/bin/env python
"""Personal inspection tool -- render views of whatever the project has built.

    python scripts/inspect_views.py                    # every available view
    python scripts/inspect_views.py --views bias_month # one or more by name
    python scripts/inspect_views.py --list             # what is available
    python scripts/inspect_views.py --dark             # dark surface
    python scripts/inspect_views.py --week 2025-07-14  # pick the sample period

TRACKED, not gitignored. This tool visualizes each stage's output and is
expected to grow with them, so it is project state rather than personal config:
keeping it in the repo means it travels with the work and cannot drift away
from the stages it inspects. Its rendered PNGs (`inspect_out/`) are ignored --
those are output, regenerated on demand.

READ-ONLY BY CONSTRUCTION
-------------------------
This tool reads `data/processed/` and writes PNGs to `inspect_out/`. It must
NEVER write anything under `data/`, and must never touch `data/raw/` at all.
`_guard_output_dir` enforces the first mechanically; the second is enforced by
there being no code path here that opens a raw file.

EXTENDING IT
------------
Add a function, decorate it with `@view("name", "one-line description")`, and
it joins `--list` and the default run. A view takes `(cfg, style)` and returns
a matplotlib Figure, or None when its inputs do not exist yet.
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, List

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from matplotlib.colors import LinearSegmentedColormap  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from wx.config import load_config  # noqa: E402
from wx.dayboundary import local_standard_index  # noqa: E402
from wx.forecast.config import load_forecast_config  # noqa: E402
from wx.features.assemble import KEY_COLUMNS, LABEL_COLUMNS  # noqa: E402
from wx.features.config import load_features_config  # noqa: E402
from wx.label.config import load_label_config  # noqa: E402
from wx.model import diagnostics, diagnostics_cache  # noqa: E402

OUTPUT_DIR = REPO_ROOT / "inspect_out"


# --------------------------------------------------------------------------
# Palette. Slots 1-2 of the reference categorical theme, plus its sequential
# blue ramp and blue<->red diverging pair. Both modes are selected, not flipped.
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class Style:
    surface: str
    ink: str
    ink_secondary: str
    muted: str
    grid: str
    axis: str
    series_1: str
    series_2: str
    seq: List[str]
    div_low: str
    div_high: str
    div_mid: str

    @property
    def seq_cmap(self):
        return LinearSegmentedColormap.from_list("seq_blue", self.seq)

    @property
    def div_cmap(self):
        return LinearSegmentedColormap.from_list(
            "div_br", [self.div_low, self.div_mid, self.div_high]
        )


LIGHT = Style(
    surface="#fcfcfb", ink="#0b0b0b", ink_secondary="#52514e", muted="#898781",
    grid="#e1e0d9", axis="#c3c2b7", series_1="#2a78d6", series_2="#eb6834",
    seq=["#cde2fb", "#9ec5f4", "#5598e7", "#2a78d6", "#184f95", "#0d366b"],
    div_low="#2a78d6", div_high="#e34948", div_mid="#f0efec",
)
DARK = Style(
    surface="#1a1a19", ink="#ffffff", ink_secondary="#c3c2b7", muted="#898781",
    grid="#2c2c2a", axis="#383835", series_1="#3987e5", series_2="#d95926",
    seq=["#cde2fb", "#9ec5f4", "#5598e7", "#3987e5", "#184f95", "#0d366b"],
    div_low="#3987e5", div_high="#e66767", div_mid="#383835",
)

VIEWS: Dict[str, tuple] = {}


def view(name: str, description: str) -> Callable:
    def register(fn: Callable) -> Callable:
        VIEWS[name] = (fn, description)
        return fn
    return register


def _guard_output_dir(path: Path) -> None:
    """This tool is read-only with respect to the data layer. Enforce it."""
    data_dir = (REPO_ROOT / "data").resolve()
    resolved = path.resolve()
    if resolved == data_dir or data_dir in resolved.parents:
        raise SystemExit(
            f"refusing to write inside the data layer ({resolved}). "
            "This tool is read-only with respect to data/."
        )


def _figure(style: Style, *args, **kwargs):
    fig, ax = plt.subplots(*args, **kwargs)
    fig.patch.set_facecolor(style.surface)
    for a in np.atleast_1d(ax).ravel():
        _style_axes(a, style)
    return fig, ax


def _style_axes(ax, style: Style) -> None:
    ax.set_facecolor(style.surface)
    ax.grid(True, color=style.grid, linewidth=0.8, alpha=0.9)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(style.axis)
        ax.spines[side].set_linewidth(1.0)
    ax.tick_params(colors=style.muted, labelsize=9, length=0)
    ax.xaxis.label.set_color(style.ink_secondary)
    ax.yaxis.label.set_color(style.ink_secondary)


def _title(ax, title: str, subtitle: str, style: Style) -> None:
    ax.set_title(title, color=style.ink, fontsize=13, fontweight="600",
                 loc="left", pad=22)
    ax.text(0, 1.015, subtitle, transform=ax.transAxes, color=style.ink_secondary,
            fontsize=9.5, va="bottom", ha="left")


def _legend(ax, style: Style, **kwargs):
    leg = ax.legend(frameon=False, fontsize=9, **kwargs)
    for text in leg.get_texts():
        text.set_color(style.ink_secondary)
    return leg


# --------------------------------------------------------------------------
# Data access -- read only, processed layer only. Raw is never opened here.
# --------------------------------------------------------------------------
def _observed(cfg) -> pd.DataFrame | None:
    path = cfg.processed_path
    if not path.exists():
        return None
    d = pd.read_parquet(path)
    if "timestamp_utc" in d.columns:
        d = d.set_index("timestamp_utc")
    return d


def _forecasts(cfg) -> pd.DataFrame | None:
    fcfg = load_forecast_config()
    path = cfg.processed_dir / f"{fcfg.nbm.station_id}_forecasts.parquet"
    if not path.exists():
        return None
    return pd.read_parquet(path)


def _labels(cfg) -> pd.DataFrame | None:
    lcfg = load_label_config()
    path = cfg.processed_dir / f"{lcfg.cli.station_id}_labels.parquet"
    if not path.exists():
        return None
    return pd.read_parquet(path)


def _labels_daily_max(cfg) -> pd.DataFrame | None:
    """CLI labels reshaped to match `_observed_daily_max`'s (day -> max) shape.

    No `min_bins` cut here: unlike the 30-minute series, a CLI label day is
    either the officially settled daily max or it is absent -- there is no
    partial-coverage case to filter, which is exactly the property that makes
    it the label source rather than `tmpf_max` (CLAUDE.md rule 1).
    """
    labels = _labels(cfg)
    if labels is None:
        return None
    good = labels.dropna(subset=["tmax_f"]).set_index("local_day")[["tmax_f"]]
    return good.rename(columns={"tmax_f": "observed_max"})


def _observed_daily_max(cfg, min_bins: int = 40) -> pd.DataFrame | None:
    """Observed daily max on the local STANDARD-time day. Shared day boundary.

    `min_bins` is an inspection cut so a day with three populated bins does not
    plot as a confident-looking point. It is NOT open decision (c).
    """
    obs = _observed(cfg)
    if obs is None:
        return None
    obs = obs[["tmpf_max"]].dropna()
    local = local_standard_index(obs.index, cfg.station)
    daily = (
        pd.DataFrame({"day": local.normalize(), "t": obs.tmpf_max.to_numpy()})
        .groupby("day")
        .agg(observed_max=("t", "max"), n_bins=("t", "size"))
    )
    return daily[daily.n_bins >= min_bins]


def _features(cfg) -> pd.DataFrame | None:
    """The stage 4 feature table. Read only, processed layer, same as the rest."""
    path = cfg.processed_dir / f"{cfg.station.id}_features_hourly.parquet"
    if not path.exists():
        return None
    return pd.read_parquet(path)


# --------------------------------------------------------------------------
# Stage 1 views
# --------------------------------------------------------------------------
@view("sample_week", "stage 1: observed 30-min series over one week")
def sample_week(cfg, style: Style, week: str | None = None):
    obs = _observed(cfg)
    if obs is None:
        return None
    start = pd.Timestamp(week or cfg.validate.sample_week_start, tz="UTC")
    window = obs.loc[start:start + pd.Timedelta(days=7)]
    if window.tmpf_mean.notna().sum() == 0:
        print(f"  sample_week: no populated bins in the week from {start.date()}")
        return None

    fig, ax = _figure(style, figsize=(11, 4.6))
    ax.plot(window.index, window.tmpf_max, color=style.series_2, linewidth=2.0,
            label="bin max", zorder=3)
    ax.plot(window.index, window.tmpf_mean, color=style.series_1, linewidth=2.0,
            label="bin mean", zorder=4)

    # Make thin bins visible rather than letting them look confident.
    thin = window[(window.n_obs > 0) & (window.n_obs < 5)]
    if len(thin):
        ax.scatter(thin.index, thin.tmpf_max, s=28, facecolor="none",
                   edgecolor=style.muted, linewidth=1.2, zorder=5,
                   label=f"thin bin, nulled (n={len(thin)})")

    _title(ax, f"Observed series — week of {start.date()}",
           f"{cfg.station.id} · 30-minute bins, left-closed · °F · gaps are absent, never filled",
           style)
    ax.set_ylabel("°F")
    _legend(ax, style, loc="upper right", ncol=3)
    fig.autofmt_xdate()
    fig.tight_layout()
    return fig


@view("coverage_month", "stage 1: share of 30-min bins carrying a temperature, by month")
def coverage_month(cfg, style: Style, **_):
    obs = _observed(cfg)
    if obs is None:
        return None
    by_month = obs.assign(month=obs.index.to_period("M")).groupby("month").agg(
        bins=("tmpf_mean", "size"), with_temp=("tmpf_mean", "count")
    )
    pct = 100 * by_month.with_temp / by_month.bins
    overall = 100 * by_month.with_temp.sum() / by_month.bins.sum()

    fig, ax = _figure(style, figsize=(11, 4.4))
    ramp = style.seq_cmap(np.clip(pct.to_numpy() / 100, 0.15, 1.0))
    ax.bar(range(len(pct)), pct.to_numpy(), color=ramp, width=0.72, zorder=3)
    ax.axhline(overall, color=style.muted, linewidth=1.5, linestyle="--", zorder=4)
    ax.text(len(pct) - 0.4, overall + 2, f"overall {overall:.1f}%",
            color=style.ink_secondary, fontsize=9, ha="right")

    # Direct-label only what the eye should stop on: the empty month and the worst.
    zero = [i for i, v in enumerate(pct.to_numpy()) if v == 0]
    for i in zero:
        ax.text(i, 3, f"{pct.index[i]}\nabsent upstream", color=style.ink_secondary,
                fontsize=8.5, ha="center", va="bottom", rotation=90)

    ax.set_xticks(range(len(pct)))
    ax.set_xticklabels([str(p) if p.month in (1, 4, 7, 10) else ""
                        for p in pct.index], rotation=0)
    ax.set_ylim(0, 105)
    ax.set_ylabel("% of bins with a temperature")
    _title(ax, "Coverage by month",
           f"{cfg.station.id} · a property of the upstream archive, not of the pipeline · nothing filled",
           style)
    fig.tight_layout()
    return fig


@view("coverage_hour", "stage 1: coverage by month x UTC hour — is missingness biased toward the peak?")
def coverage_hour(cfg, style: Style, **_):
    obs = _observed(cfg)
    if obs is None:
        return None
    frame = pd.DataFrame({
        "month": obs.index.to_period("M").astype(str),
        "hour": obs.index.hour,
        "has": obs.tmpf_mean.notna().to_numpy(),
    })
    grid = frame.pivot_table(index="hour", columns="month", values="has",
                             aggfunc="mean") * 100

    fig, ax = _figure(style, figsize=(12, 4.8))
    im = ax.imshow(grid.to_numpy(), aspect="auto", origin="lower",
                   cmap=style.seq_cmap, vmin=0, vmax=100)
    ax.grid(False)
    ax.set_xticks(range(len(grid.columns)))
    ax.set_xticklabels([c if c[5:7] in ("01", "07") else ""
                        for c in grid.columns], rotation=0)
    ax.set_yticks(range(0, 24, 3))
    ax.set_ylabel("UTC hour")
    cbar = fig.colorbar(im, ax=ax, pad=0.015)
    cbar.set_label("% of bins with a temperature", color=style.ink_secondary, fontsize=9)
    cbar.ax.tick_params(colors=style.muted, labelsize=9, length=0)
    cbar.outline.set_visible(False)

    by_hour = frame.groupby("hour").has.mean() * 100
    _title(ax, "Coverage by month and UTC hour",
           f"flat vertical bands = missingness does not favour any hour "
           f"(range {by_hour.min():.0f}–{by_hour.max():.0f}%), so gaps cost sample size, not the peak",
           style)
    fig.tight_layout()
    return fig


@view("gaps", "stage 1: distribution of gap lengths in the observed series")
def gaps(cfg, style: Style, **_):
    obs = _observed(cfg)
    if obs is None:
        return None
    populated = obs[obs.tmpf_mean.notna()]
    deltas = populated.index.to_series().diff().dt.total_seconds() / 3600
    g = deltas[deltas > 0.5]
    if g.empty:
        return None

    fig, ax = _figure(style, figsize=(9, 4.2))
    bins = np.logspace(np.log10(max(g.min(), 0.5)), np.log10(g.max()), 40)
    ax.hist(g, bins=bins, color=style.series_1, zorder=3)
    ax.set_xscale("log")
    ax.set_xlabel("gap length (hours, log scale)")
    ax.set_ylabel("count")
    ax.axvline(cfg.validate.gap_hours, color=style.series_2, linewidth=2.0,
               label=f"report threshold {cfg.validate.gap_hours:.0f}h", zorder=4)
    _legend(ax, style, loc="upper right")
    _title(ax, "Gaps in the observed series",
           f"{len(g):,} gaps · median {g.median():.1f}h · longest {g.max():.0f}h · none filled",
           style)
    fig.tight_layout()
    return fig


# --------------------------------------------------------------------------
# Stage 2 views
# --------------------------------------------------------------------------
@view("forecast_vs_observed", "stage 2: forecast daily max vs observed, by lead day")
def forecast_vs_observed(cfg, style: Style, **_):
    fc, daily = _forecasts(cfg), _observed_daily_max(cfg)
    if fc is None or daily is None:
        return None
    mx = fc[fc.txn_kind == "max"].copy()
    mx["lead_day"] = (mx.lead_hours / 24).astype(int) + 1
    joined = mx.join(daily, on="target_local_day", how="inner")

    leads = [1, 3, 7]
    fig, axes = _figure(style, 1, len(leads), figsize=(12.5, 4.4), sharex=True, sharey=True)
    lo = min(joined.observed_max.min(), joined.txn.min()) - 3
    hi = max(joined.observed_max.max(), joined.txn.max()) + 3

    for ax, lead in zip(np.atleast_1d(axes), leads):
        sub = joined[joined.lead_day == lead]
        ax.plot([lo, hi], [lo, hi], color=style.muted, linewidth=1.5,
                linestyle="--", zorder=2)
        ax.scatter(sub.observed_max, sub.txn, s=14, color=style.series_1,
                   alpha=0.35, linewidth=0, zorder=3)
        bias = (sub.txn - sub.observed_max).mean()
        mae = (sub.txn - sub.observed_max).abs().mean()
        ax.set_title(f"lead day {lead}   n={len(sub):,}\nbias {bias:+.2f} °F · MAE {mae:.2f} °F",
                     color=style.ink_secondary, fontsize=10, loc="left", pad=8)
        ax.set_xlabel("observed daily max (°F)")
        ax.set_xlim(lo, hi)
        ax.set_ylim(lo, hi)
    np.atleast_1d(axes)[0].set_ylabel("forecast txn (°F)")

    fig.suptitle("Forecast daily max vs observed — dashed line is perfect agreement",
                 color=style.ink, fontsize=13, fontweight="600", x=0.007, y=0.975,
                 ha="left")
    fig.text(0.007, 0.917,
             "NBM as-issued · both models pooled · compared against stage 1 bins, "
             "NOT CLI · comparison only, nothing reconciled",
             color=style.ink_secondary, fontsize=9.5, ha="left", va="top")
    fig.tight_layout(rect=(0, 0, 1, 0.895))
    return fig


@view("bias_lead", "stage 2: bias and MAE by lead time — the flat-bias finding")
def bias_lead(cfg, style: Style, **_):
    fc, daily = _forecasts(cfg), _observed_daily_max(cfg)
    if fc is None or daily is None:
        return None
    mx = fc[fc.txn_kind == "max"].copy()
    mx["lead_day"] = (mx.lead_hours / 24).astype(int) + 1
    joined = mx.join(daily, on="target_local_day", how="inner")
    joined["error"] = joined.txn - joined.observed_max
    by = joined.groupby("lead_day").error.agg(
        bias="mean", mae=lambda s: s.abs().mean())

    fig, ax = _figure(style, figsize=(9.5, 4.6))
    ax.axhline(0, color=style.axis, linewidth=1.2, zorder=2)
    ax.plot(by.index, by.mae, color=style.series_2, linewidth=2.0,
            marker="o", markersize=8, label="MAE", zorder=4)
    ax.plot(by.index, by.bias, color=style.series_1, linewidth=2.0,
            marker="o", markersize=8, label="bias (forecast − observed)", zorder=5)

    # Direct-label the endpoints only -- the comparison the finding rests on.
    # MAE is unsigned by construction, so it never wears a +/- sign.
    for series, color, signed in ((by.bias, style.series_1, True),
                                  (by.mae, style.series_2, False)):
        for x in (series.index.min(), series.index.max()):
            label = f"{series[x]:+.2f}" if signed else f"{series[x]:.2f}"
            ax.annotate(label, (x, series[x]), textcoords="offset points",
                        xytext=(0, 11), ha="center", fontsize=9, color=color,
                        fontweight="600")

    ax.set_xlabel("lead (days ahead)")
    ax.set_ylabel("°F")
    ax.set_xticks(by.index)
    _legend(ax, style, loc="upper left")
    _title(ax, "Bias is flat across lead time while MAE triples",
           "a bias that does not decay with lead is a systematic offset, not forecast difficulty",
           style)
    fig.tight_layout()
    return fig


@view("bias_month", "stage 2: bias by calendar month — the seasonal sign flip")
def bias_month(cfg, style: Style, **_):
    fc, daily = _forecasts(cfg), _observed_daily_max(cfg)
    if fc is None or daily is None:
        return None
    mx = fc[fc.txn_kind == "max"].copy()
    joined = mx.join(daily, on="target_local_day", how="inner")
    joined["error"] = joined.txn - joined.observed_max
    by = joined.groupby(joined.target_local_day.dt.month).error.mean()

    limit = float(np.abs(by).max()) * 1.15
    fig, ax = _figure(style, figsize=(9.5, 4.6))
    colors = style.div_cmap((by.to_numpy() / limit + 1) / 2)
    ax.bar(by.index, by.to_numpy(), color=colors, width=0.68, zorder=3)
    ax.axhline(0, color=style.axis, linewidth=1.4, zorder=4)

    for month, value in by.items():
        offset = 9 if value >= 0 else -9
        ax.annotate(f"{value:+.2f}", (month, value), textcoords="offset points",
                    xytext=(0, offset), ha="center",
                    va="bottom" if value >= 0 else "top",
                    fontsize=8.5, color=style.ink_secondary)

    ax.set_xticks(range(1, 13))
    ax.set_xticklabels(["Jan", "Feb", "Mar", "Apr", "May", "Jun",
                        "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"])
    ax.set_ylabel("bias (°F)")
    ax.set_ylim(-limit, limit)
    _title(ax, "The bias flips sign with the season",
           f"April {by.get(4, float('nan')):+.2f} °F vs June {by.get(6, float('nan')):+.2f} °F — "
           "a single global intercept would be wrong in both directions",
           style)
    fig.tight_layout()
    return fig


# --------------------------------------------------------------------------
# Stage 3 views
# --------------------------------------------------------------------------
@view("label_coverage", "stage 3: CLI label coverage by month — the labels table, not the feature series")
def label_coverage(cfg, style: Style, **_):
    labels = _labels(cfg)
    if labels is None:
        return None
    present = labels.dropna(subset=["tmax_f"])
    expected = pd.date_range(cfg.date_range.start, cfg.date_range.end, freq="D")
    by_month = pd.DataFrame({"day": expected}).assign(
        present=lambda d: d.day.isin(present.local_day), month=lambda d: d.day.dt.to_period("M")
    ).groupby("month").present.agg(["sum", "size"])
    pct = 100 * by_month["sum"] / by_month["size"]

    fig, ax = _figure(style, figsize=(11, 4.4))
    ramp = style.seq_cmap(np.clip(pct.to_numpy() / 100, 0.15, 1.0))
    ax.bar(range(len(pct)), pct.to_numpy(), color=ramp, width=0.72, zorder=3)
    missing_months = [i for i, v in enumerate(pct.to_numpy()) if v < 100]
    for i in missing_months:
        ax.text(i, pct.to_numpy()[i] - 3, f"{pct.index[i]}", color=style.ink_secondary,
                fontsize=8.5, ha="center", va="top", rotation=90)

    ax.set_xticks(range(len(pct)))
    ax.set_xticklabels([str(p) if p.month in (1, 4, 7, 10) else ""
                        for p in pct.index], rotation=0)
    ax.set_ylim(0, 105)
    ax.set_ylabel("% of days with a CLI label")
    overall = 100 * present.local_day.nunique() / len(expected)
    _title(ax, "CLI label coverage by month",
           f"{cfg.station.id} · {overall:.1f}% overall vs stage 1's 73.9% feature-series coverage · "
           f"{len(missing_months)} month(s) short a day, nothing filled",
           style)
    fig.tight_layout()
    return fig


@view("label_bias_lead", "stage 3: bias/MAE by lead time against real CLI labels, vs the old provisional numbers")
def label_bias_lead(cfg, style: Style, **_):
    fc, daily = _forecasts(cfg), _labels_daily_max(cfg)
    if fc is None or daily is None:
        return None
    mx = fc[fc.txn_kind == "max"].copy()
    mx["lead_day"] = (mx.lead_hours / 24).astype(int) + 1
    joined = mx.join(daily, on="target_local_day", how="inner")
    joined["error"] = joined.txn - joined.observed_max
    by = joined.groupby("lead_day").error.agg(bias="mean", mae=lambda s: s.abs().mean())

    # The numbers this view supersedes: stage 2's sanity check measured against
    # stage 1's 30-minute bins, flagged there as provisional pending CLI labels.
    # See docs/forecast_extraction.md's "Sanity check against stage 1".
    PRIOR_POOLED_BIAS = -0.69
    PRIOR_POOLED_MAE = 3.45

    fig, ax = _figure(style, figsize=(9.5, 4.6))
    ax.axhline(0, color=style.axis, linewidth=1.2, zorder=2)
    ax.plot(by.index, by.mae, color=style.series_2, linewidth=2.0,
            marker="o", markersize=8, label="MAE (vs CLI)", zorder=4)
    ax.plot(by.index, by.bias, color=style.series_1, linewidth=2.0,
            marker="o", markersize=8, label="bias (vs CLI)", zorder=5)
    ax.axhline(PRIOR_POOLED_BIAS, color=style.series_1, linewidth=1.3,
               linestyle=":", zorder=3, label=f"prior pooled bias {PRIOR_POOLED_BIAS:+.2f} (vs stage 1 bins)")
    ax.axhline(PRIOR_POOLED_MAE, color=style.series_2, linewidth=1.3,
               linestyle=":", zorder=3, label=f"prior pooled MAE {PRIOR_POOLED_MAE:.2f} (vs stage 1 bins)")

    pooled_bias = joined.error.mean()
    pooled_mae = joined.error.abs().mean()
    ax.set_xlabel("lead (days ahead)")
    ax.set_ylabel("°F")
    ax.set_xticks(by.index)
    _legend(ax, style, loc="upper left")
    _title(ax, "Re-measured against the real CLI label",
           f"pooled bias {pooled_bias:+.2f} °F (was {PRIOR_POOLED_BIAS:+.2f}), "
           f"pooled MAE {pooled_mae:.2f} °F (was {PRIOR_POOLED_MAE:.2f}) · comparison only",
           style)
    fig.tight_layout()
    return fig


# --------------------------------------------------------------------------
# Stage 4 -- the feature tables. CLAUDE.md rule 10: each stage adds views for
# what it produced, or this tool drifts away from the stages it inspects.
# --------------------------------------------------------------------------
@view("feature_coverage", "stage 4: observation coverage per row — the basis of decision (c)")
def feature_coverage(cfg, style: Style):
    frame = _features(cfg)
    if frame is None:
        return None
    fcfg = load_features_config()
    fig, axes = _figure(style, 1, 2, figsize=(13, 5))

    ax = axes[0]
    ax.hist(frame["obs_coverage_24h"], bins=25, color=style.series_1, alpha=0.85)
    ax.set_xlabel("share of the trailing 24h of bins the row may see that carry a temperature")
    ax.set_ylabel("rows")
    _title(ax, "What each hourly row gets to see",
           f"{len(frame):,} rows, post-cut at >= {fcfg.min_window_coverage_frac:.0%}", style)

    ax = axes[1]
    for target, colour in (("today", style.series_1), ("tomorrow", style.series_2)):
        sub = frame[frame[f"tmax_f_{target}"].notna()]
        by_hour = sub.groupby("hour_lst").size()
        ax.plot(by_hour.index, by_hour.values, color=colour, linewidth=2.2,
                marker="o", markersize=3.5, label=f"target: {target}")
    ax.set_xlabel("cutoff hour, local standard time")
    ax.set_ylabel("labelled rows retained")
    ax.set_xticks(range(0, 24, 3))
    ax.set_ylim(bottom=0)
    _legend(ax, style, loc="lower right")
    _title(ax, "The cut keeps every hour, for both targets",
           "flat means it is not stripping the hours the daily maximum occurs in", style)
    fig.tight_layout()
    return fig


@view("feature_freshness", "stage 4: forecast age through the day, both targets")
def feature_freshness(cfg, style: Style):
    frame = _features(cfg)
    if frame is None:
        return None
    fig, (ax, ax2) = _figure(style, 1, 2, figsize=(14, 5))
    for target, colour in (("today", style.series_1), ("tomorrow", style.series_2)):
        by_hour = frame.groupby("hour_lst")[f"fcst_{target}_age_h"].median()
        ax.plot(by_hour.index, by_hour.values, color=colour, linewidth=2.2,
                marker="o", markersize=3.5, label=f"daily max for {target}")
        have = frame.groupby("hour_lst")[f"fcst_{target}_tmp_rest_max_f"].apply(
            lambda s: s.notna().mean())
        ax2.plot(have.index, have.values, color=colour, linewidth=2.2,
                 marker="o", markersize=3.5, label=f"{target}")
    ax.set_xlabel("cutoff hour, local standard time")
    ax.set_ylabel("median age of the run in hand (h)")
    ax.set_xticks(range(0, 24, 3))
    _legend(ax, style, loc="upper left")
    _title(ax, "How stale the forecast in hand is",
           "previous-completed-cycle policy: a run counts only once a later cycle has fired",
           style)
    ax2.set_xlabel("cutoff hour, local standard time")
    ax2.set_ylabel("share of rows with a rest-of-day forecast")
    ax2.set_ylim(0, 1.05)
    ax2.set_xticks(range(0, 24, 3))
    _legend(ax2, style, loc="lower left")
    _title(ax2, "…and when there is still day left to forecast",
           "absent by construction once no forecast hour of that day is still ahead", style)
    fig.tight_layout()
    return fig


@view("feature_information", "stage 4: what each target still has to predict, hour by hour")
def feature_information(cfg, style: Style):
    frame = _features(cfg)
    if frame is None:
        return None
    fig, (ax, ax2) = _figure(style, 1, 2, figsize=(13.5, 5))

    # LEFT -- only meaningful for `today`. The running max is of the row's OWN
    # day, so "how much of the high is still to come" is a question that only
    # exists for the target that day IS. Plotting `tomorrow` here too would
    # look almost identical and mean nothing: consecutive days have similar
    # highs, so the curves track for a reason that has nothing to do with the
    # model's information.
    d = frame.dropna(subset=["day_tmpf_max_so_far", "tmax_f_today"]).copy()
    d["gap"] = d["tmax_f_today"] - d["day_tmpf_max_so_far"]
    by_hour = d.groupby("hour_lst")["gap"].agg(
        median="median", p75=lambda s: s.quantile(0.75), p95=lambda s: s.quantile(0.95))
    ax.fill_between(by_hour.index, 0, by_hour["p95"], color=style.seq[1], alpha=0.55,
                    label="95th percentile")
    ax.fill_between(by_hour.index, 0, by_hour["p75"], color=style.seq[3], alpha=0.75,
                    label="75th percentile")
    ax.plot(by_hour.index, by_hour["median"], color=style.ink, linewidth=2.2, label="median")
    ax.axhline(0, color=style.axis, linewidth=1.0)
    ax.set_xlabel("cutoff hour, local standard time")
    ax.set_ylabel("°F of today's official high still to come")
    ax.set_xticks(range(0, 24, 3))
    _legend(ax, style, loc="upper right")
    _title(ax, "Target `today`: the gap closes by early afternoon",
           "CLI label minus the running observed max — label is CLI, running max is a feature",
           style)

    # RIGHT -- a difficulty measure that IS comparable across both targets:
    # how wrong the raw NBM daily max in hand is. Comparison only; nothing here
    # corrects either series.
    for target, colour in (("today", style.series_1), ("tomorrow", style.series_2)):
        sub = frame.dropna(subset=[f"fcst_{target}_txn_f", f"tmax_f_{target}"])
        err = (sub[f"fcst_{target}_txn_f"] - sub[f"tmax_f_{target}"]).abs()
        by_hour = err.groupby(sub["hour_lst"]).mean()
        ax2.plot(by_hour.index, by_hour.values, color=colour, linewidth=2.4,
                 marker="o", markersize=3.5, label=f"target: {target}")
    ax2.set_xlabel("cutoff hour, local standard time")
    ax2.set_ylabel("MAE of the NBM daily max in hand (°F)")
    ax2.set_xticks(range(0, 24, 3))
    ax2.set_ylim(bottom=0)
    _legend(ax2, style, loc="lower right")
    _title(ax2, "…and `tomorrow` is the harder problem all day",
           "raw forecast error, comparison only — neither series is corrected", style)
    fig.tight_layout()
    return fig


# --------------------------------------------------------------------------
# Stage 4b -- feature validation. Two artifacts, deliberately minimal:
#   feature_summary_stats -- one table: null%, moments, quartiles and Spearman
#     rho vs both CLI labels, for every engineered feature (quality + an early
#     features-vs-label signal screen in one place).
#   feature_nulls -- the one thing the table cannot show: null rate OVER TIME,
#     as a gap-staleness regression tripwire.
# (An earlier draft also had feature_distributions and feature_label_signal;
# dropped for volume -- their content is in the table. See docs/STATE.md.)
# CLAUDE.md rule 10: the stage that produced the check adds its views.
# --------------------------------------------------------------------------
def _feature_groups(frame: pd.DataFrame):
    """Split the feature table's columns into (numeric, datetime) features.

    Keys and labels are excluded -- those are not engineered features. Both
    label columns are kept aside as the signal-check targets.
    """
    features = [c for c in frame.columns if c not in KEY_COLUMNS + LABEL_COLUMNS]
    numeric, datetime = [], []
    for c in features:
        if pd.api.types.is_datetime64_any_dtype(frame[c]):
            datetime.append(c)
        elif pd.api.types.is_numeric_dtype(frame[c]):
            numeric.append(c)
    return sorted(numeric), sorted(datetime)


def _as_float(series: pd.Series) -> pd.Series:
    return pd.to_numeric(series, errors="coerce").astype("float64")


def _spearman_vs_labels(frame: pd.DataFrame, numeric: list[str]) -> pd.DataFrame:
    """Spearman rho of each numeric feature against each CLI label.

    Rank correlation, not Pearson: it is monotonic-not-linear robust and this
    is only a "does this column carry any signal" screen, not a model.
    """
    out = {}
    for target in ("tmax_f_today", "tmax_f_tomorrow"):
        lab = _as_float(frame[target])
        out[target] = {
            c: _as_float(frame[c]).corr(lab, method="spearman") for c in numeric
        }
    return pd.DataFrame(out)


@view("feature_nulls", "stage 4b: feature null rate by month — the gap-staleness regression tripwire")
def feature_nulls(cfg, style: Style):
    """The one thing feature_summary_stats' null% column cannot show: null rate
    OVER TIME. A solid horizontal band on a feature that should be dense is a
    gap-staleness regression (docs/feature_engineering.md, defect 1)."""
    frame = _features(cfg)
    if frame is None:
        return None
    numeric, datetime = _feature_groups(frame)
    null_rate = frame[numeric + datetime].isna().mean()
    ever_null = null_rate[null_rate > 0].sort_values(ascending=False).index.tolist()
    if not ever_null:
        return None

    month = frame["local_day"].dt.to_period("M").astype(str)
    grid = frame[ever_null].isna().groupby(month).mean().T * 100

    fig, ax = _figure(style, figsize=(13, max(4, len(ever_null) * 0.34 + 1.6)))
    im = ax.imshow(grid.to_numpy(), aspect="auto", cmap=style.seq_cmap,
                   vmin=0, vmax=max(1.0, float(grid.to_numpy().max())))
    ax.grid(False)
    ax.set_yticks(range(len(grid.index)))
    ax.set_yticklabels(grid.index, fontsize=8)
    ax.set_xticks(range(len(grid.columns)))
    ax.set_xticklabels([c if c[5:7] in ("01", "07") else "" for c in grid.columns], fontsize=8)
    ax.set_xlabel("local-standard month of the row")
    ax.set_ylabel(f"engineered feature (only the {len(ever_null)} that ever null)")
    cbar = fig.colorbar(im, ax=ax, pad=0.02)
    cbar.set_label("% of that month's delivered rows where the feature is null",
                   color=style.ink_secondary, fontsize=9)
    cbar.ax.tick_params(colors=style.muted, labelsize=8, length=0)
    cbar.outline.set_visible(False)
    _title(ax, "Feature null rate by month",
           f"{cfg.station.id} · delivered table · a solid horizontal band on a feature "
           "that should be dense is a gap-staleness regression", style)
    fig.tight_layout()
    return fig


@view("feature_summary_stats", "stage 4b: summary-statistics table for every engineered feature")
def feature_summary_stats(cfg, style: Style):
    frame = _features(cfg)
    if frame is None:
        return None
    numeric, datetime = _feature_groups(frame)
    rho = _spearman_vs_labels(frame, numeric)

    rows = []
    for col in numeric:
        s = _as_float(frame[col])
        d = s.dropna()
        rows.append([
            col, f"{100 * (1 - len(d) / len(frame)):.1f}",
            f"{d.mean():.2f}" if len(d) else "—",
            f"{d.std():.2f}" if len(d) else "—",
            f"{d.min():.2f}" if len(d) else "—",
            f"{d.quantile(.25):.2f}" if len(d) else "—",
            f"{d.median():.2f}" if len(d) else "—",
            f"{d.quantile(.75):.2f}" if len(d) else "—",
            f"{d.max():.2f}" if len(d) else "—",
            f"{rho.loc[col, 'tmax_f_today']:+.2f}",
            f"{rho.loc[col, 'tmax_f_tomorrow']:+.2f}",
        ])
    for col in datetime:
        d = frame[col].dropna()
        span = f"{d.min():%Y-%m} → {d.max():%Y-%m}" if len(d) else "—"
        rows.append([col, f"{100 * (1 - len(d) / len(frame)):.1f}",
                     span, "", "", "", "", "", "", "", ""])

    headers = ["feature", "null%", "mean", "std", "min", "p25", "p50", "p75", "max",
               "ρ today", "ρ tmrw"]
    col_widths = [0.24, 0.06] + [0.085] * 9

    fig = plt.figure(figsize=(15, max(6, len(rows) * 0.32 + 1.6)))
    fig.patch.set_facecolor(style.surface)
    ax = fig.add_axes((0.01, 0.01, 0.98, 0.93))
    ax.axis("off")
    table = ax.table(cellText=rows, colLabels=headers, colWidths=col_widths,
                     loc="upper center", cellLoc="right", bbox=[0, 0, 1, 1])
    table.auto_set_font_size(False)
    table.set_fontsize(7.5)
    datetime_first_row = len(numeric) + 1  # +1 for the header row
    for (r, c), cell in table.get_celld().items():
        cell.set_edgecolor(style.grid)
        cell.set_facecolor(style.surface)
        cell.get_text().set_color(style.ink if r == 0 else style.ink_secondary)
        if r == 0:
            cell.get_text().set_fontweight("600")
        if c == 0 or (r >= datetime_first_row and c == 2):
            cell.get_text().set_ha("left")
        if r >= datetime_first_row and c == 2:
            cell.get_text().set_clip_on(False)

    fig.suptitle(f"Summary statistics — all {len(numeric) + len(datetime)} engineered features",
                 color=style.ink, fontsize=13, fontweight="600", x=0.01, y=0.99, ha="left")
    fig.text(0.01, 0.965,
             f"{cfg.station.id} · delivered table · {len(frame):,} rows · datetime features show "
             "their span, not moments · ρ is Spearman vs the CLI label",
             color=style.ink_secondary, fontsize=9.5, ha="left", va="top")
    return fig


# --------------------------------------------------------------------------
# Stage 6 views -- model diagnostics. TRAIN and VAL only; test is never loaded
# or scored. Predicted frames come from a self-invalidating render cache under
# inspect_out/ (wx.model.diagnostics_cache; --refresh forces a refit). The cache
# is never a model input.
# --------------------------------------------------------------------------
_PREDICTIONS: Dict[str, pd.DataFrame] = {}
_REFRESH = False  # set by --refresh in main()
_FACETS = [(t, sp) for t in diagnostics.TARGETS for sp in diagnostics.SCORED_SPLITS]


def _model_predictions() -> Dict[str, pd.DataFrame]:
    for target in diagnostics.TARGETS:
        if target not in _PREDICTIONS:
            _PREDICTIONS[target] = diagnostics_cache.load_or_fit(
                target, OUTPUT_DIR, refresh=_REFRESH)
    return _PREDICTIONS


def _pit_mean_cdf(lo: np.ndarray, hi: np.ndarray, n_bins: int) -> np.ndarray:
    """Non-randomized PIT (Czado, Gneiting & Held 2009). Per row, the PIT CDF is
    0 below F(y-1), 1 above F(y), linear between. Averaged over rows and
    differenced at the bin edges, then scaled to a density (flat = 1.0).
    A zero-mass label (hi == lo) contributes a step at lo."""
    edges = np.linspace(0, 1, n_bins + 1)
    width = hi - lo
    mean_cdf = []
    for u in edges:
        with np.errstate(divide="ignore", invalid="ignore"):
            f = np.where(width > 0, np.clip((u - lo) / width, 0, 1), (u > lo).astype(float))
        mean_cdf.append(f.mean())
    return np.diff(mean_cdf) * n_bins


@view("model_pit", "stage 6: PIT calibration histogram (mean-CDF, 10 bins), model x split, train/val only")
def model_pit(cfg, style: Style):
    preds = _model_predictions()
    n_bins = 10
    fig, axes = _figure(style, 2, 2, figsize=(11, 8), sharey=True)
    for ax, (target, split) in zip(axes.ravel(), _FACETS):
        g = preds[target][preds[target]["split"] == split]
        density = _pit_mean_cdf(g["cdf_lo"].to_numpy(), g["cdf_hi"].to_numpy(), n_bins)
        centers = (np.arange(n_bins) + 0.5) / n_bins
        ax.bar(centers, density, width=1 / n_bins * 0.92,
               color=style.series_1 if split == "train" else style.series_2)
        ax.axhline(1.0, color=style.ink_secondary, linewidth=1, linestyle="--")
        ax.set_xlim(0, 1)
        ax.set_title(f"{target} · {split} ({'in-sample' if split == 'train' else 'out-of-sample'})"
                     f" · n={len(g):,}", color=style.ink, fontsize=10.5, loc="left")
        ax.set_xlabel("PIT value")
        ax.set_ylabel("density (flat = 1.0)")
    fig.suptitle("PIT calibration histogram", color=style.ink, fontsize=13,
                 fontweight="600", x=0.01, ha="left")
    fig.text(0.01, 0.925, "flat = calibrated · U = overconfident · central hump = underconfident"
             " · non-randomized mean-CDF PIT for a discrete distribution",
             color=style.ink_secondary, fontsize=9.5, ha="left")
    fig.text(0.01, 0.01,
             "Rows are strongly autocorrelated within a day (24 hourly rows share one outcome), so the "
             "effective sample is closer to days than rows:\nonly gross shape (a clear U or hump) is "
             "interpretable, not bar-to-bar wiggle. No sampling band is drawn. Test split excluded.",
             color=style.ink_secondary, fontsize=8.5, ha="left", va="bottom")
    fig.tight_layout(rect=(0, 0.06, 1, 0.92))
    return fig


@view("model_residual_vs_level", "stage 6: signed residual vs predicted level, NBM baseline overlaid, model x split")
def model_residual_vs_level(cfg, style: Style):
    preds = _model_predictions()
    width, min_rows = 5, 20
    edges = np.arange(0, 105, width)
    fig, axes = _figure(style, 2, 2, figsize=(12, 8.5), sharex=True, sharey=True)
    for ax, (target, split) in zip(axes.ravel(), _FACETS):
        g = preds[target][preds[target]["split"] == split].copy()
        g["model_res"] = g["expected"] - g["y"]
        g["base_res"] = g["baseline"] - g["y"]
        g["bucket"] = pd.cut(g["expected"], edges)  # grouped by the MODEL's level, for both
        grp = g.groupby("bucket", observed=True)
        n = grp.size()
        keep = n[n >= min_rows].index
        mid = np.array([iv.mid for iv in keep])
        m = grp["model_res"].mean().loc[keep]
        q1 = grp["model_res"].quantile(.25).loc[keep]
        q3 = grp["model_res"].quantile(.75).loc[keep]
        b = grp["base_res"].mean().loc[keep]
        ax.fill_between(mid, q1, q3, color=style.series_1, alpha=0.18, linewidth=0)
        ax.plot(mid, m, color=style.series_1, marker="o", markersize=4, label="model (expected − label)")
        ax.plot(mid, b, color=style.series_2, marker="s", markersize=4, label="NBM txn baseline (txn − label)")
        ax.axhline(0, color=style.ink_secondary, linewidth=1)
        ax.set_title(f"{target} · {split} ({'in-sample' if split == 'train' else 'out-of-sample'})"
                     f" · n={len(g):,} · {len(keep)}/{len(n[n > 0])} buckets shown",
                     color=style.ink, fontsize=10.5, loc="left")
        ax.set_xlabel("model's predicted expected high (°F), 5°F buckets")
        ax.set_ylabel("mean signed residual (°F)")
    _legend(axes[0, 0], style, loc="upper right")
    fig.suptitle("Signed residual vs predicted level", color=style.ink, fontsize=13,
                 fontweight="600", x=0.01, ha="left")
    fig.text(0.01, 0.925, "bucket mean (line) · model IQR (band) · positive = over-forecast"
             f" · buckets with <{min_rows} rows suppressed", color=style.ink_secondary,
             fontsize=9.5, ha="left")
    fig.text(0.01, 0.01,
             "The baseline line is NBM error on the rows the MODEL placed in each bucket, not NBM error at that "
             "temperature (both lines share the same rows).\nVal tails are thin (smallest shown bucket ≈21 rows), "
             "so read the extreme buckets from the in-sample train facets. Test split excluded.",
             color=style.ink_secondary, fontsize=8.5, ha="left", va="bottom")
    fig.tight_layout(rect=(0, 0.06, 1, 0.92))
    return fig


# --------------------------------------------------------------------------
def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--views", nargs="*", default=None, help="view names (default: all)")
    parser.add_argument("--list", action="store_true", help="list available views")
    parser.add_argument("--dark", action="store_true", help="render on the dark surface")
    parser.add_argument("--week", default=None, help="YYYY-MM-DD for the sample-week view")
    parser.add_argument("--refresh", action="store_true",
                        help="stage 6 views: ignore the render cache and refit the models")
    parser.add_argument("--out", default=str(OUTPUT_DIR), help="output directory")
    args = parser.parse_args()

    if args.list:
        for name, (_, description) in VIEWS.items():
            print(f"  {name:22s} {description}")
        return 0

    global _REFRESH
    _REFRESH = args.refresh
    out_dir = Path(args.out)
    _guard_output_dir(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    style = DARK if args.dark else LIGHT
    cfg = load_config()
    names = args.views or list(VIEWS)
    unknown = [n for n in names if n not in VIEWS]
    if unknown:
        raise SystemExit(f"unknown view(s) {unknown}; try --list")

    suffix = "_dark" if args.dark else ""
    written = 0
    for name in names:
        fn, _ = VIEWS[name]
        kwargs = {"week": args.week} if name == "sample_week" else {}
        figure = fn(cfg, style, **kwargs)
        if figure is None:
            print(f"  {name}: inputs not built yet, skipped")
            continue
        path = out_dir / f"{name}{suffix}.png"
        figure.savefig(path, dpi=150, facecolor=style.surface)
        plt.close(figure)
        print(f"  {name} -> {path}")
        written += 1

    print(f"\n{written} view(s) written to {out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
