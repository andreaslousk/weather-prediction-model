#!/usr/bin/env python
"""Build the archived as-issued forecasts table: fetch -> cache -> key -> validate.

    python scripts/build_forecasts.py              # fill gaps, rebuild, validate
    python scripts/build_forecasts.py --no-fetch   # rebuild from cache only
    python scripts/build_forecasts.py --force      # re-download every month

ARCHIVED AS-ISSUED FORECASTS ONLY. No reanalysis enters this pipeline.
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from wx.config import load_config  # noqa: E402
from wx.forecast import build, validate  # noqa: E402
from wx.forecast.config import load_forecast_config  # noqa: E402
from wx.forecast.fetch import backfill_nbm  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default=None, help="path to config.yaml")
    parser.add_argument("--no-fetch", action="store_true", help="use only cached months")
    parser.add_argument("--force", action="store_true", help="re-download cached months")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s",
        datefmt="%H:%M:%S",
    )

    cfg = load_config(args.config) if args.config else load_config()
    fcfg = load_forecast_config(args.config) if args.config else load_forecast_config()

    print(f"NBM station {fcfg.nbm.station_id}, models {list(fcfg.nbm.models)}, "
          f"{cfg.date_range.start} .. {cfg.date_range.end}")
    print(f"daily window: local standard time, UTC{cfg.station.standard_utc_offset_hours:+d} "
          f"year round (validated against {cfg.station.timezone})")

    if not args.no_fetch:
        report = backfill_nbm(cfg, fcfg, cfg.date_range.start, cfg.date_range.end,
                              force=args.force)
        print(f"\nbackfill: {report.summary()}")
        if report.failed:
            print(f"WARNING: {len(report.failed)} chunk(s) failed: {report.failed}")
        if report.empty:
            print(f"NOTE: archive returned nothing for: {report.empty}")

    frame = build.build_forecasts(cfg, fcfg)
    path = cfg.processed_dir / f"{fcfg.nbm.station_id}_forecasts.parquet"
    build.write(frame, path)

    validate.run_all(frame, cfg, fcfg)

    print(f"\nwrote {len(frame):,} rows -> {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
