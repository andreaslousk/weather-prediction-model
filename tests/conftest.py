"""Shared fixtures for the stage 4b feature-validation suite.

These tests codify what stage 4 verified by hand, so it becomes standing rather
than re-done from scratch each session (see docs/feature_engineering.md and the
stage-4 entries in docs/STATE.md).

Two kinds of test live here:

  * HERMETIC -- build a synthetic stage-1/2/3 input, run the stage-4 code, assert
    on the result. These need no `data/` and always run.
  * AGAINST THE DELIVERED TABLE -- load `data/processed/*.parquet` and check the
    real artifact. `data/` is gitignored, so these skip cleanly when it is
    absent rather than failing.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from wx.config import load_config  # noqa: E402
from wx.features.config import load_features_config  # noqa: E402
from wx.forecast.config import load_forecast_config  # noqa: E402
from wx.label.config import load_label_config  # noqa: E402


@pytest.fixture(scope="session")
def cfg():
    return load_config()


@pytest.fixture(scope="session")
def fcfg():
    return load_features_config()


@pytest.fixture(scope="session")
def fcst_cfg():
    return load_forecast_config()


@pytest.fixture(scope="session")
def label_cfg():
    return load_label_config()


def _require(path: Path) -> Path:
    if not path.exists():
        pytest.skip(f"{path.relative_to(REPO_ROOT)} not present (data/ is gitignored)")
    return path


@pytest.fixture(scope="session")
def sources(cfg, fcst_cfg, label_cfg):
    """Stage 1/2/3 processed outputs, loaded exactly as build_features does."""
    from build_features import _load_sources

    _require(cfg.processed_path)
    _require(cfg.processed_dir / f"{fcst_cfg.nbm.station_id}_forecasts.parquet")
    _require(cfg.processed_dir / f"{label_cfg.cli.station_id}_labels.parquet")
    observed, forecasts, labels = _load_sources(cfg, fcst_cfg, label_cfg)
    return observed, forecasts, labels


@pytest.fixture(scope="session")
def built(sources, cfg, fcfg):
    """The pre-coverage-cut frame, rebuilt from source this session."""
    from wx.features import assemble

    observed, forecasts, labels = sources
    frame, counts = assemble.build(observed, forecasts, labels, cfg, fcfg)
    return frame, counts


@pytest.fixture(scope="session")
def built_cut(built, fcfg):
    """The delivered shape: pre-cut frame with decision (c)'s coverage cut applied."""
    from wx.features import assemble

    frame, _ = built
    return assemble.apply_coverage_cut(frame, fcfg).reset_index(drop=True)


@pytest.fixture(scope="session")
def delivered(cfg):
    """The feature table as last written to data/processed/."""
    path = cfg.processed_dir / f"{cfg.station.id}_features_hourly.parquet"
    return pd.read_parquet(_require(path))
