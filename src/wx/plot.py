"""Sample-week chart for the validation report.

One form, one job: show that the 30-minute series looks like real weather --
smooth diurnal cycles, max riding just above mean, no flat spots or spikes.
Two series on one shared degF axis, so no second y-scale is involved.
"""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import pandas as pd

# Categorical slots 1 and 2 of the reference palette, light surface.
SERIES_MEAN = "#2a78d6"
SERIES_MAX = "#eb6834"
SURFACE = "#fcfcfb"
TEXT_PRIMARY = "#0b0b0b"
TEXT_SECONDARY = "#52514e"
GRID = "#dedddb"


def sample_week(frame: pd.DataFrame, start: pd.Timestamp, path: Path) -> Path | None:
    """Render one week of the resampled series to PNG. Returns None if empty."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.dates as mdates
    import matplotlib.pyplot as plt

    window = frame.loc[start : start + timedelta(days=7)]
    if window.empty or window["tmpf_mean"].isna().all():
        return None

    fig, ax = plt.subplots(figsize=(11, 4.2), dpi=160)
    fig.patch.set_facecolor(SURFACE)
    ax.set_facecolor(SURFACE)

    # Max sits above mean by construction; drawing the gap makes intra-bin
    # spread legible without a third series.
    ax.fill_between(
        window.index, window["tmpf_mean"], window["tmpf_max"],
        color=SERIES_MAX, alpha=0.10, linewidth=0,
    )
    ax.plot(window.index, window["tmpf_max"], color=SERIES_MAX, linewidth=2, label="30-min max")
    ax.plot(window.index, window["tmpf_mean"], color=SERIES_MEAN, linewidth=2, label="30-min mean")

    ax.grid(True, color=GRID, linewidth=0.8, alpha=0.9)
    ax.set_axisbelow(True)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(GRID)

    ax.set_ylabel("degrees F", color=TEXT_SECONDARY, fontsize=9)
    ax.tick_params(colors=TEXT_SECONDARY, labelsize=9, length=0)
    ax.xaxis.set_major_locator(mdates.DayLocator())
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%a %d %b"))

    ax.set_title(
        f"Sample week, {start.date()} — resampled 30-minute series (UTC)",
        color=TEXT_PRIMARY, fontsize=11, loc="left", pad=12,
    )
    legend = ax.legend(frameon=False, loc="upper left", ncols=2, fontsize=9)
    for text in legend.get_texts():
        text.set_color(TEXT_SECONDARY)

    path.parent.mkdir(parents=True, exist_ok=True)
    fig.tight_layout()
    fig.savefig(path, facecolor=SURFACE)
    plt.close(fig)
    return path
