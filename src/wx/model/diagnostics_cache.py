"""Self-invalidating RENDER cache for stage 6's predicted frames.

Never a model input: it stores only the output of `diagnostics.scored_predictions`
so re-rendering a view does not refit (13 + 28 min). The key covers everything
that could change those predictions -- the `model:` config block, the predictor
list, the git SHA, the bytes of `src/wx/model/*.py` (a dirty tree has the same
SHA as a clean one), and the feature table's size and mtime. Any change is a
cache miss; a miss refits. `refresh=True` forces one.
"""

from __future__ import annotations

import hashlib
import subprocess
from pathlib import Path

import pandas as pd
import pyarrow.parquet as pq
import yaml

from ..config import DEFAULT_CONFIG, load_config
from . import diagnostics, features

MODEL_DIR = Path(__file__).resolve().parent
REPO_ROOT = MODEL_DIR.parents[2]


def _git_sha() -> str:
    out = subprocess.run(["git", "rev-parse", "HEAD"], cwd=REPO_ROOT,
                         capture_output=True, text=True)
    return out.stdout.strip() if out.returncode == 0 else "no-git"


def cache_key(target: str) -> str:
    cfg = load_config()
    table = cfg.processed_dir / f"{cfg.station.id}_features_hourly.parquet"
    with open(DEFAULT_CONFIG) as handle:
        model_block = yaml.safe_dump(yaml.safe_load(handle)["model"], sort_keys=True)
    predictors = features.predictors_for(target, pq.ParquetFile(table).schema.names)
    stat = table.stat()
    h = hashlib.sha256()
    for part in (target, model_block, "|".join(predictors), _git_sha(),
                 f"{stat.st_size}:{stat.st_mtime_ns}", repr(diagnostics.FIT_KWARGS)):
        h.update(part.encode())
        h.update(b"\0")
    for src in sorted(MODEL_DIR.glob("*.py")):
        h.update(src.read_bytes())
    return h.hexdigest()[:16]


def load_or_fit(target: str, cache_dir: Path, refresh: bool = False) -> pd.DataFrame:
    key = cache_key(target)
    path = cache_dir / f"model_predictions_{target}_{key}.parquet"
    if path.exists() and not refresh:
        print(f"  [{target}] predictions: cache hit ({path.name})")
        return pd.read_parquet(path)
    print(f"  [{target}] predictions: cache {'refresh' if refresh else 'miss'} -- refitting")
    frame = diagnostics.scored_predictions(target)
    cache_dir.mkdir(parents=True, exist_ok=True)
    for stale in cache_dir.glob(f"model_predictions_{target}_*.parquet"):
        stale.unlink()
    frame.to_parquet(path)
    return frame
