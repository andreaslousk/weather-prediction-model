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
from wx.label.config import load_label_config  # noqa: E402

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


def _features(cfg, model: str) -> pd.DataFrame | None:
    """A stage 4 feature table, or None if this stage has not been built yet."""
    from wx.features.build import path_for
    from wx.features.config import load_feature_config
    path = path_for(model, cfg, load_feature_config())
    if not path.exists():
        return None
    return pd.read_parquet(path)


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
# --------------------------------------------------------------------------
# Stage 4 views
# --------------------------------------------------------------------------
@view("feature_coverage", "stage 4: per-day coverage vs the gate (c) threshold, both models")
def feature_coverage(cfg, style: Style, **_):
    from wx.features.config import load_feature_config
    from wx.features.windows import DAY_BEFORE, DAY_OF
    fcfg = load_feature_config()
    tables = {m: _features(cfg, m) for m in (DAY_BEFORE, DAY_OF)}
    if any(t is None for t in tables.values()):
        return None

    fig, axes = _figure(style, 1, 2, figsize=(12, 4.6), sharey=True)
    for ax, (model, frame) in zip(axes, tables.items()):
        year = frame.local_day.dt.year
        by = frame.groupby(year).coverage_ok.agg(["sum", "size"])
        pct = 100 * by["sum"] / by["size"]
        ramp = style.seq_cmap(np.clip(pct.to_numpy() / 100, 0.2, 1.0))
        ax.bar(range(len(pct)), pct.to_numpy(), color=ramp, width=0.6, zorder=3)
        for i, v in enumerate(pct.to_numpy()):
            ax.text(i, v + 1.5, f"{int(by['sum'].iloc[i])}", ha="center",
                    fontsize=9, color=style.ink_secondary, fontweight="600")
        ax.set_xticks(range(len(pct)))
        ax.set_xticklabels([str(y) for y in pct.index])
        ax.set_ylim(0, 105)
        window = ("day D−1, 48 bins" if model == DAY_BEFORE
                  else f"day D before {fcfg.day_of_cutoff_local_hour:02d} LST, "
                       f"{int(fcfg.day_of_cutoff_local_hour * 2)} bins")
        ax.set_xlabel(f"{model}  ·  window: {window}")
    axes[0].set_ylabel(f"% of days meeting coverage ≥ {fcfg.min_coverage_frac:.0%}")

    kept = {m: int((t.coverage_ok & t.tmax_f.notna()).sum()) for m, t in tables.items()}
    _title(axes[0], "Gate (c): days meeting the coverage threshold, by model and year",
           f"bar labels are day counts · trainable rows (coverage + a CLI label): "
           f"day-before {kept[DAY_BEFORE]:,}, day-of {kept[DAY_OF]:,} of {len(tables[DAY_BEFORE]):,} · "
           f"the build drops none of them",
           style)
    fig.tight_layout()
    return fig


@view("feature_freshness", "stage 4: why a later cutoff buys no fresher NBM daily maximum")
def feature_freshness(cfg, style: Style, **_):
    """The structural finding behind the day-of model's design.

    Reads the stage 2 forecasts table rather than a feature table, because the
    point is a property of the NBM archive itself: as a cutoff moves later
    through day D, the freshest available `txn` maximum stops improving at +17h
    while the hourly `tmp` covering the afternoon keeps getting fresher.
    """
    from wx.features.config import load_feature_config
    fc = _forecasts(cfg)
    if fc is None:
        return None
    fcfg = load_feature_config()
    offset = pd.Timedelta(cfg.station.standard_offset)
    fc = fc.copy()
    fc["day"] = pd.to_datetime(fc.target_local_day)
    fc["hour"] = (fc.target_time + offset).dt.tz_localize(None).dt.hour
    day_start = fc.day.dt.tz_localize("UTC") - offset

    hours = list(range(0, 19, 3))
    txn_lead, tmp_lead = [], []
    is_txn = (fc.txn_kind == "max") & fc.txn.notna()
    in_peak = (fc.hour >= fcfg.peak_start) & (fc.hour < fcfg.peak_end) & fc.tmp.notna()
    for cut in hours:
        available = fc.issue_time < (day_start + pd.Timedelta(hours=cut))
        # An hourly forecast only counts while the hour is still ahead of the cutoff.
        txn_lead.append(fc[available & is_txn].groupby("day").lead_hours.min().median())
        ahead = in_peak & (fc.hour >= cut)
        tmp_lead.append(fc[available & ahead].groupby("day").lead_hours.min().median())

    fig, ax = _figure(style, figsize=(10, 4.8))
    ax.plot(hours, txn_lead, color=style.series_1, linewidth=2.2, marker="o",
            markersize=8, zorder=5, label="freshest NBM txn daily max")
    ax.plot(hours, tmp_lead, color=style.series_2, linewidth=2.2, marker="o",
            markersize=8, zorder=4, label="freshest NBM hourly tmp still ahead")
    ax.axvline(fcfg.day_of_cutoff_local_hour, color=style.muted, linewidth=1.2,
               linestyle="--", zorder=2)
    ax.annotate(f"chosen cutoff · {fcfg.day_of_cutoff_local_hour:02d} LST",
                (fcfg.day_of_cutoff_local_hour, min(tmp_lead)), textcoords="offset points",
                xytext=(8, 14), fontsize=9, color=style.ink_secondary)
    floor = min(v for v in txn_lead if v == v)
    ax.annotate(f"floors at +{floor:.0f}h", (hours[-1], floor), textcoords="offset points",
                xytext=(-6, 10), ha="right", fontsize=9, color=style.series_1,
                fontweight="600")

    ax.set_xticks(hours)
    ax.set_xticklabels([f"{h:02d}" for h in hours])
    ax.set_xlabel("cutoff (local standard hour on day D)")
    ax.set_ylabel("median lead of the freshest available forecast (h)")
    _legend(ax, style, loc="center right")
    _title(ax, "A later cutoff buys no fresher NBM daily maximum",
           "it floors at +17h — the day-of model's forecast-side gain is the hourly series, not the max",
           style)
    fig.tight_layout()
    return fig


@view("feature_skill", "stage 4: headline feature error vs the CLI label, day-before vs day-of")
def feature_skill(cfg, style: Style, **_):
    from wx.features.windows import DAY_BEFORE, DAY_OF
    tables = {m: _features(cfg, m) for m in (DAY_BEFORE, DAY_OF)}
    if any(t is None for t in tables.values()):
        return None

    series = {}
    for model, frame in tables.items():
        good = frame[frame.coverage_ok & frame.tmax_f.notna()]
        candidates = {"NBM txn-max": good.fc_txn_nbs,
                      "NBM peak-hour tmp": good.fc_peak_tmp_max}
        if "today_tmax" in good.columns:
            candidates["observed so far"] = good.today_tmax
            candidates["max(observed, tmp)"] = good[
                ["today_tmax", "fc_peak_tmp_max"]].max(axis=1)
        series[model] = {name: (v - good.tmax_f).abs().mean()
                         for name, v in candidates.items()}

    names = sorted({n for d in series.values() for n in d}, key=lambda n: -series[DAY_OF].get(n, 0))
    fig, ax = _figure(style, figsize=(10.5, 4.6))
    x = np.arange(len(names))
    width = 0.38
    for offset, (model, values) in zip((-width / 2, width / 2), series.items()):
        heights = [values.get(n, np.nan) for n in names]
        colour = style.series_1 if model == DAY_BEFORE else style.series_2
        ax.bar(x + offset, heights, width=width, color=colour, zorder=3, label=model)
        for i, h in enumerate(heights):
            if not np.isnan(h):
                ax.text(x[i] + offset, h + 0.05, f"{h:.2f}", ha="center",
                        fontsize=8.5, color=colour, fontweight="600")
    ax.set_xticks(x)
    ax.set_xticklabels(names, fontsize=9)
    ax.set_ylabel("MAE vs CLI label (°F)")
    _legend(ax, style, loc="upper right")
    _title(ax, "What each information set is worth, before any model is fitted",
           "single-feature MAE on trainable rows — NOT model results; the day-of "
           "advantage comes from day D's own observations, not from a fresher forecast",
           style)
    fig.tight_layout()
    return fig


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--views", nargs="*", default=None, help="view names (default: all)")
    parser.add_argument("--list", action="store_true", help="list available views")
    parser.add_argument("--dark", action="store_true", help="render on the dark surface")
    parser.add_argument("--week", default=None, help="YYYY-MM-DD for the sample-week view")
    parser.add_argument("--out", default=str(OUTPUT_DIR), help="output directory")
    args = parser.parse_args()

    if args.list:
        for name, (_, description) in VIEWS.items():
            print(f"  {name:22s} {description}")
        return 0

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
