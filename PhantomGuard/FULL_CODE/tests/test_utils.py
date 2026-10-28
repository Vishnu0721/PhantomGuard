from __future__ import annotations

import numpy as np
import pandas as pd

from src.utils import (consecutive_count, group_cumsum, group_ffill, group_shift, group_starts, rolling_mean,
                       rolling_sum)


def _frame():
    rng = np.random.default_rng(0)
    sid = np.repeat([0, 1, 2], [7, 5, 9])
    v = rng.poisson(2, len(sid)).astype(float)
    v[[2, 9, 15]] = np.nan
    return sid, v


def test_rolling_mean_excludes_current_and_respects_groups():
    sid, v = _frame()
    starts = group_starts(sid)
    got = rolling_mean(v, starts, window=3, min_periods=1, exclude_current=True)
    exp = pd.Series(v).groupby(sid).transform(lambda s: s.shift(1).rolling(3, min_periods=1).mean()).to_numpy()
    np.testing.assert_allclose(got, exp, equal_nan=True)


def test_rolling_sum_matches_pandas():
    sid, v = _frame()
    got = rolling_sum(v, group_starts(sid), window=4)
    exp = pd.Series(np.nan_to_num(v)).groupby(sid).transform(lambda s: s.rolling(4, min_periods=1).sum()).to_numpy()
    np.testing.assert_allclose(got, exp)


def test_group_shift_and_cumsum():
    sid, v = _frame()
    starts = group_starts(sid)
    exp = pd.Series(v).groupby(sid).shift(1).to_numpy()
    np.testing.assert_allclose(group_shift(v, starts, 1), exp, equal_nan=True)
    exp_cs = pd.Series(np.nan_to_num(v)).groupby(sid).cumsum().to_numpy()
    np.testing.assert_allclose(group_cumsum(v, sid), exp_cs)


def test_group_ffill_does_not_cross_series():
    sid = np.array([0, 0, 0, 1, 1])
    v = np.array([1.0, np.nan, np.nan, np.nan, 5.0])
    np.testing.assert_allclose(group_ffill(v, sid), [1, 1, 1, np.nan, 5], equal_nan=True)


def test_consecutive_count_resets():
    sid = np.array([0, 0, 0, 0, 1, 1])
    flag = np.array([1, 1, 0, 1, 1, 1], dtype=bool)
    np.testing.assert_array_equal(consecutive_count(flag, group_starts(sid)), [1, 2, 0, 1, 1, 2])
