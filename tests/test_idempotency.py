"""Repeated builds produce identical output, and the coverage-cut round-trips.

docs/STATE.md / docs/feature_engineering.md: this stage fetches nothing -- it
replays stages 1-3, so `--no-fetch` is by construction -- and rebuilding either
way "costs under a second". Stage 4 demonstrated the round-trip by hand; this
makes it standing.
"""

from __future__ import annotations

import socket
import subprocess
import sys
from pathlib import Path

import pandas as pd
import pytest

from wx.features import assemble

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_build_is_deterministic(sources, cfg, fcfg):
    """Two builds in one session agree with each other."""
    observed, forecasts, labels = sources
    first, c1 = assemble.build(observed, forecasts, labels, cfg, fcfg)
    second, c2 = assemble.build(observed, forecasts, labels, cfg, fcfg)
    pd.testing.assert_frame_equal(first, second)
    assert c1 == c2


def test_rebuild_matches_the_delivered_artifact(built_cut, delivered):
    """A fresh build equals the table currently on disk -- distinct from
    determinism above: this catches a working copy left stale after a code
    change, not two builds disagreeing. check_dtype=False because a parquet
    round-trip carries pytz.UTC where an in-memory build carries
    datetime.timezone.utc (src/wx/features/utc.py); values match exactly."""
    rebuilt = built_cut[delivered.columns].reset_index(drop=True)
    pd.testing.assert_frame_equal(rebuilt, delivered, check_dtype=False)


def test_no_fetch_round_trip_is_network_free(cfg, fcst_cfg, label_cfg, fcfg, delivered, monkeypatch):
    """`--no-fetch` by construction: load from the processed layer and build,
    with all sockets hard-blocked, and still reproduce the delivered table
    (CLAUDE.md rule 5 -- replayable from cache at no network cost)."""
    from build_features import _load_sources

    def _blocked(*_a, **_k):
        raise AssertionError("stage 4 build opened a socket -- it must fetch nothing")

    monkeypatch.setattr(socket, "socket", _blocked)
    observed, forecasts, labels = _load_sources(cfg, fcst_cfg, label_cfg)
    frame, _ = assemble.build(observed, forecasts, labels, cfg, fcfg)
    cut = assemble.apply_coverage_cut(frame, fcfg).reset_index(drop=True)
    pd.testing.assert_frame_equal(cut[delivered.columns], delivered, check_dtype=False)


def test_coverage_cut_is_a_pure_filter(built, fcfg):
    frame, _ = built
    once = assemble.apply_coverage_cut(frame, fcfg)
    twice = assemble.apply_coverage_cut(once, fcfg)
    pd.testing.assert_frame_equal(once.reset_index(drop=True), twice.reset_index(drop=True))


def test_no_coverage_cut_superset_filters_to_the_cut(built, built_cut, fcfg):
    frame, _ = built
    audit = frame  # what --no-coverage-cut writes
    filtered = audit[audit["obs_coverage_24h"] >= fcfg.min_window_coverage_frac]
    filtered = filtered.reset_index(drop=True)
    pd.testing.assert_frame_equal(filtered[built_cut.columns], built_cut)


@pytest.mark.slow
def test_build_script_round_trips_on_disk(cfg, tmp_path):
    """Two consecutive runs of the entry point write byte-identical frames."""
    path = cfg.processed_dir / f"{cfg.station.id}_features_hourly.parquet"
    if not (cfg.processed_path.exists() and path.exists()):
        pytest.skip("data/ not present")

    before = pd.read_parquet(path)
    env_cmd = [sys.executable, "scripts/build_features.py"]
    for _ in range(2):
        result = subprocess.run(env_cmd, cwd=REPO_ROOT, capture_output=True, text=True)
        assert result.returncode == 0, result.stderr
    after = pd.read_parquet(path)
    pd.testing.assert_frame_equal(before, after)
