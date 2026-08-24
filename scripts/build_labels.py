#!/usr/bin/env python
"""Build the labels table: fetch -> cache -> extract -> validate.

    python scripts/build_labels.py              # fill gaps, rebuild, validate
    python scripts/build_labels.py --no-fetch   # rebuild from cache only
    python scripts/build_labels.py --force      # re-download every year

THE HARD LABEL RULE: the daily-high label is the official NWS Daily Climate
Report (CLI) daily max. Nothing else. See CLAUDE.md rule 1.
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pandas as pd  # noqa: E402

from wx.config import load_config  # noqa: E402
from wx.forecast.config import load_forecast_config  # noqa: E402
from wx.label import build, validate  # noqa: E402
from wx.label.config import load_label_config  # noqa: E402
from wx.label.fetch import backfill_labels  # noqa: E402
from wx.label.revisions import archive_transmissions, flagged_rows, read_cached  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--config", default=None, help="path to config.yaml")
    parser.add_argument("--no-fetch", action="store_true", help="use only cached years")
    parser.add_argument("--force", action="store_true", help="re-download cached years")
    parser.add_argument("--no-bias-rerun", action="store_true",
                        help="skip the stage 2 bias re-run against these labels")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s",
        datefmt="%H:%M:%S",
    )

    cfg = load_config(args.config) if args.config else load_config()
    lcfg = load_label_config(args.config) if args.config else load_label_config()

    print(f"CLI station {lcfg.cli.station_id}, {cfg.date_range.start} .. {cfg.date_range.end}")
    print(f"daily window: local standard time, UTC{cfg.station.standard_utc_offset_hours:+d} "
          f"year round (validated against {cfg.station.timezone})")

    if not args.no_fetch:
        report = backfill_labels(lcfg, cfg.fetch, cfg.date_range.start, cfg.date_range.end,
                                 force=args.force)
        print(f"\nbackfill: {report.summary()}")
        if report.failed:
            print(f"WARNING: {len(report.failed)} year(s) failed: {report.failed}")

    frame = build.build_labels(lcfg, cfg.date_range.start, cfg.date_range.end)
    path = cfg.processed_dir / f"{lcfg.cli.station_id}_labels.parquet"
    build.write(frame, path)

    validate.run_all(frame, cfg, lcfg)

    flagged = flagged_rows(frame)
    transmissions_by_day = {}
    for _, row in flagged.iterrows():
        day = row.local_day.date()
        transmissions_by_day[day] = (
            archive_transmissions(lcfg, cfg.fetch, day) if not args.no_fetch
            else read_cached(lcfg, day)
        )
    validate.report_revisions(flagged, transmissions_by_day)

    if not args.no_bias_rerun:
        fcfg = load_forecast_config(args.config) if args.config else load_forecast_config()
        forecasts_path = cfg.processed_dir / f"{fcfg.nbm.station_id}_forecasts.parquet"
        if forecasts_path.exists():
            forecasts = pd.read_parquet(forecasts_path)
            validate.bias_vs_forecasts(frame, forecasts)
        else:
            print(f"\nNOTE: {forecasts_path} not built yet -- skipping the bias re-run")

    print(f"\nwrote {len(frame):,} rows -> {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
