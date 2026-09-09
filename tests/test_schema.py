"""Schema and shape of the feature table -- one row per (local_day, hour) key.

Codifies the structural claims in docs/feature_engineering.md#output-schema:
the key is unique, every hour is present before the coverage cut, and the two
label columns are present-or-only-individually-absent, never both missing.
"""

from __future__ import annotations

import pandas as pd
import pytest

from wx.features import validate
from wx.features.assemble import LABEL_COLUMNS

EXPECTED_HOURS = set(range(24))


def test_key_is_unique(built_cut):
    dup = built_cut.duplicated(["local_day", "hour_lst"])
    assert not dup.any(), f"{dup.sum()} rows share a (local_day, hour_lst) key"
    assert built_cut["cutoff"].is_unique


def test_one_row_per_hour_before_the_cut(built):
    """Every local-standard hour in range produces exactly one row (pre-cut)."""
    frame, counts = built
    # build() has already dropped rows with no intersecting source; the hours
    # themselves must still all be represented.
    assert set(frame["hour_lst"]) == EXPECTED_HOURS
    per_key = frame.groupby(["local_day", "hour_lst"]).size()
    assert (per_key == 1).all()


def test_targets_are_the_row_day_and_the_next(built_cut):
    assert (built_cut["target_today"] == built_cut["local_day"]).all()
    delta = built_cut["target_tomorrow"] - built_cut["local_day"]
    assert (delta == pd.Timedelta(days=1)).all()


def test_both_labels_present_as_columns(built_cut):
    for column in LABEL_COLUMNS:
        assert column in built_cut.columns


def test_no_row_missing_both_labels(built, built_cut):
    """A row missing ONE label is kept (still trains the other target); a row
    missing BOTH trains nothing and must not survive assemble.build. General
    invariant -- not tied to any particular date or count."""
    for frame in (built[0], built_cut):
        both_null = frame["tmax_f_today"].isna() & frame["tmax_f_tomorrow"].isna()
        assert not both_null.any(), f"{both_null.sum()} rows carry neither label"


def test_both_labels_null_invariant_is_asserted_on_the_frame():
    """The check itself fires on a hand-built frame that violates it (hermetic)."""
    good = pd.DataFrame({"tmax_f_today": [70.0, None], "tmax_f_tomorrow": [None, 71.0]})
    validate.assert_every_row_trains_something(good)  # one label each -> ok

    bad = pd.DataFrame({"tmax_f_today": [70.0, None], "tmax_f_tomorrow": [69.0, None]})
    with pytest.raises(AssertionError, match="neither"):
        validate.assert_every_row_trains_something(bad)


def test_delivered_table_shape_is_current(delivered):
    """The delivered artifact is 21,539 x 68 (docs/STATE.md, stage 4b). A
    deliberate change to the build updates this number with its PR."""
    assert delivered.shape == (21539, 68)
