#!/usr/bin/env python
"""Build the 30-minute training series: fetch -> cache -> QC -> resample.

    python scripts/build_dataset.py              # fill gaps, rebuild, validate
    python scripts/build_dataset.py --no-fetch   # rebuild from cache only
    python scripts/build_dataset.py --force      # re-download every month
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from wx import fetch, plot, qc, resample, validate  # noqa: E402
from wx.cache import RawCache  # noqa: E402
from wx.config import load_config  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default=None, help="path to config.yaml")
    parser.add_argument("--no-fetch", action="store_true", help="use only cached months")
    parser.add_argument("--force", action="store_true", help="re-download cached months")
    parser.add_argument("--no-plot", action="store_true", help="skip the sample-week PNG")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s",
        datefmt="%H:%M:%S",
    )

    cfg = load_config(args.config) if args.config else load_config()
    print(f"station {cfg.station.id} (IEM id {cfg.station.network_id}), "
          f"{cfg.date_range.start} .. {cfg.date_range.end}, tz {cfg.station.timezone}")

    if not args.no_fetch:
        report = fetch.backfill(cfg, force=args.force)
        if report.failed:
            print(f"WARNING: {len(report.failed)} month(s) failed: {report.failed}")

    chunks = fetch.planned_chunks(cfg)
    cache = RawCache(cfg)
    missing = [c.label for c in chunks if not cache.has(c)]
    if missing:
        print(f"WARNING: {len(missing)} month(s) absent from cache: {missing}")

    raw = cache.load_all(chunks)
    print(f"\nloaded {len(raw):,} raw 1-minute rows from {len(chunks) - len(missing)} cached month(s)")

    cleaned, qc_report = qc.clean(raw, cfg)
    print("\n=== QC (1-minute stream) ===")
    for line in qc_report.lines():
        print(f"  {line}")

    thirty = resample.to_30min(cleaned, cfg)
    path = resample.write(thirty, cfg)

    validate.report(thirty, cfg)

    if not args.no_plot:
        png = plot.sample_week(
            thirty, __import__("pandas").Timestamp(cfg.validate.sample_week_start, tz="UTC"),
            cfg.processed_dir / f"{cfg.station.network_id}_sample_week.png",
        )
        if png:
            print(f"\nsample-week chart -> {png}")

    print(f"\nwrote {len(thirty):,} rows -> {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
