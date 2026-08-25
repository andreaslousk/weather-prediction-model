#!/usr/bin/env python
"""Build the stage 4 feature tables: derive -> assert causality -> validate.

    python scripts/build_features.py             # rebuild both tables
    python scripts/build_features.py --model day_of

Derived-layer only. This stage fetches NOTHING -- it replays stages 1-3's
processed outputs, so it is `--no-fetch` by construction and costs the upstream
services nothing (CLAUDE.md rule 5).

THE HARD LABEL RULE: the target is the official CLI daily max from
KNYC_labels.parquet. Nothing else -- never tmpf_max, never a forecast txn,
never a running max (CLAUDE.md rule 1).

DECISION (c) IS RESOLVED (session 5, confirmed at the gate): a row counts as a
training row when at least `features.min_window_coverage_frac` of the trailing
24h of bins it may see carries a temperature. The cut is APPLIED by default and
its cost is printed. `--no-coverage-cut` writes the unfiltered tables instead,
for auditing what the cut removed -- this stage fetches nothing, so rebuilding
either way costs under a second.
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pandas as pd  # noqa: E402

from wx.config import load_config  # noqa: E402
from wx.features import assemble, validate  # noqa: E402
from wx.features.config import load_features_config  # noqa: E402
from wx.forecast.config import load_forecast_config  # noqa: E402
from wx.label.config import load_label_config  # noqa: E402
from wx.features.utc import canonical, canonical_frame  # noqa: E402

BUILDERS = {
    "day_before": assemble.build_day_before,
    "day_of": assemble.build_day_of,
}


def _load_sources(cfg, fcst_cfg, label_cfg):
    observed = pd.read_parquet(cfg.processed_path)
    if "timestamp_utc" in observed.columns:
        observed = observed.set_index("timestamp_utc")
    forecasts = pd.read_parquet(
        cfg.processed_dir / f"{fcst_cfg.nbm.station_id}_forecasts.parquet")
    labels = pd.read_parquet(
        cfg.processed_dir / f"{label_cfg.cli.station_id}_labels.parquet")
    observed.index = canonical(observed.index)
    forecasts = canonical_frame(forecasts, ["issue_time", "target_time"])
    return observed.sort_index(), forecasts, labels


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--config", default=None, help="path to config.yaml")
    parser.add_argument("--model", choices=sorted(BUILDERS), action="append",
                        help="build only this table (repeatable; default: both)")
    parser.add_argument("--no-coverage-cut", action="store_true",
                        help="write every row instead of applying decision (c)'s "
                             "coverage cut; for auditing what the cut removes")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)-7s %(message)s",
                        datefmt="%H:%M:%S")

    load = (lambda fn: fn(args.config) if args.config else fn())
    cfg = load(load_config)
    fcst_cfg = load(load_forecast_config)
    label_cfg = load(load_label_config)
    feat_cfg = load(load_features_config)

    observed, forecasts, labels = _load_sources(cfg, fcst_cfg, label_cfg)
    print(f"sources: {len(observed):,} observed bins · {len(forecasts):,} forecast rows "
          f"· {len(labels):,} CLI labels")
    print(f"daily window: local standard time, UTC{cfg.station.standard_utc_offset_hours:+d} "
          f"year round (validated against {cfg.station.timezone})")
    print(f"observation lag: {feat_cfg.observation_lag_bins} x {cfg.resample.bin} "
          "-- a bin is readable only once it has closed")

    for name in (args.model or sorted(BUILDERS)):
        frame, counts = BUILDERS[name](observed, forecasts, labels, cfg, feat_cfg)
        validate.report_build(name, counts)
        validate.run_all(name, frame, labels, cfg, feat_cfg)
        if not args.no_coverage_cut:
            frame = assemble.apply_coverage_cut(frame, feat_cfg)
            validate.report_cut(name, counts["rows_kept"], len(frame), feat_cfg)
        else:
            print(f"\n{name}: --no-coverage-cut -- decision (c)'s cut NOT applied")
        path = cfg.processed_dir / f"{cfg.station.id}_features_{name}.parquet"
        assemble.write(frame, path)
        print(f"\nwrote {len(frame):,} rows x {frame.shape[1]} cols -> {path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
