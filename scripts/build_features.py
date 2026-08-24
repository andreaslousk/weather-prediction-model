#!/usr/bin/env python
"""Build the stage 4 feature tables: one per model, each causal to its own cutoff.

    python scripts/build_features.py            # build both, validate both
    python scripts/build_features.py --model day_of

This stage reads only `data/processed/` -- stages 1, 2 and 3's outputs -- and
never the network or the raw layer, so it is always a replay and there is no
--no-fetch flag to pass.

THE LABEL IS `tmax_f` FROM THE CLI TABLE (rule 1). `tmpf_max` appears in these
tables as an input and must never be used as the target.
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pandas as pd  # noqa: E402

from wx.config import load_config  # noqa: E402
from wx.features import build, validate  # noqa: E402
from wx.features.config import load_feature_config  # noqa: E402
from wx.features.windows import MODELS  # noqa: E402
from wx.forecast.config import load_forecast_config  # noqa: E402
from wx.label.config import load_label_config  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--config", default=None, help="path to config.yaml")
    parser.add_argument("--model", choices=MODELS, default=None,
                        help="build one model only (default: both)")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s",
                        datefmt="%H:%M:%S")

    cfg = load_config(args.config) if args.config else load_config()
    fcfg = load_feature_config(args.config) if args.config else load_feature_config()
    nbm = load_forecast_config(args.config) if args.config else load_forecast_config()
    lcfg = load_label_config(args.config) if args.config else load_label_config()

    obs = pd.read_parquet(cfg.processed_path)
    forecasts = pd.read_parquet(cfg.processed_dir / f"{nbm.nbm.station_id}_forecasts.parquet")
    labels = pd.read_parquet(cfg.processed_dir / f"{lcfg.cli.station_id}_labels.parquet")

    print(f"station {cfg.station.id}, {cfg.date_range.start} .. {cfg.date_range.end}")
    print(f"daily window: local standard time, UTC{cfg.station.standard_utc_offset_hours:+d} year round")
    print(f"day-of cutoff: {fcfg.day_of_cutoff_local_hour:02d}:00 local standard time")
    print(f"sources: {len(obs):,} observed bins, {len(forecasts):,} forecast rows, "
          f"{len(labels):,} labels")

    wanted = [args.model] if args.model else list(MODELS)
    for model in wanted:
        frame = build.build(model, obs, forecasts, labels, cfg, fcfg)
        validate.run_all(frame, obs, labels, cfg, fcfg, model)
        path = build.path_for(model, cfg, fcfg)
        build.write(frame, path)
        print(f"\nwrote {len(frame):,} rows x {frame.shape[1]} cols -> {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
