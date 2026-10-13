"""Shared helpers: logging and fast group-wise operations on a panel sorted by (series, date)."""
from __future__ import annotations

import json
import logging
from pathlib import Path

import numpy as np
import pandas as pd


def get_logger(name: str = "phantomguard") -> logging.Logger:
    logger = logging.getLogger(name)
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(asctime)s | %(levelname)s | %(message)s", "%H:%M:%S"))
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
    return logger


def write_json(obj, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, default=_json_default), encoding="utf-8")


def read_json(path: Path, default=None):
    if not Path(path).exists():
        return default
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _json_default(o):
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating,)):
        return None if np.isnan(o) else float(o)
    if isinstance(o, (pd.Timestamp,)):
        return o.strftime("%Y-%m-%d")
    if isinstance(o, np.ndarray):
        return o.tolist()
    return str(o)


# ---------------------------------------------------------------------------
# Group helpers. All assume rows are sorted by series then date with no gaps
# (preprocessing builds a complete daily grid), so a row offset equals a day offset.
# ---------------------------------------------------------------------------

def group_starts(series_codes: np.ndarray) -> np.ndarray:
    starts = np.ones(len(series_codes), dtype=bool)
    if len(series_codes) > 1:
        starts[1:] = series_codes[1:] != series_codes[:-1]
    return starts


def group_start_index(starts: np.ndarray) -> np.ndarray:
    idx = np.arange(len(starts))
    return np.maximum.accumulate(np.where(starts, idx, 0))


def group_shift(values: np.ndarray, starts: np.ndarray, periods: int = 1, fill=np.nan) -> np.ndarray:
    values = np.asarray(values, dtype=float)
    out = np.full(len(values), fill, dtype=float)
    if periods <= 0 or len(values) <= periods:
        return out if periods > 0 else values.copy()
    out[periods:] = values[:-periods]
    start_idx = group_start_index(starts)
    pos = np.arange(len(values)) - start_idx
    out[pos < periods] = fill
    return out


def _window_bounds(starts: np.ndarray, window: int, exclude_current: bool):
    n = len(starts)
    i = np.arange(n)
    start_idx = group_start_index(starts)
    hi = i if exclude_current else i + 1          # exclusive upper bound in cumsum space
    lo = np.maximum(hi - window, start_idx)
    lo = np.minimum(lo, hi)
    return lo, hi


def rolling_sum(values: np.ndarray, starts: np.ndarray, window: int, exclude_current: bool = False) -> np.ndarray:
    v = np.nan_to_num(np.asarray(values, dtype=float))
    cs = np.concatenate([[0.0], np.cumsum(v)])
    lo, hi = _window_bounds(starts, window, exclude_current)
    return cs[hi] - cs[lo]


def rolling_mean(values: np.ndarray, starts: np.ndarray, window: int, min_periods: int = 1,
                 exclude_current: bool = True) -> np.ndarray:
    """Mean of non-NaN values over the trailing window (by default excluding the current row)."""
    v = np.asarray(values, dtype=float)
    valid = ~np.isnan(v)
    cs = np.concatenate([[0.0], np.cumsum(np.where(valid, v, 0.0))])
    cc = np.concatenate([[0.0], np.cumsum(valid.astype(float))])
    lo, hi = _window_bounds(starts, window, exclude_current)
    total = cs[hi] - cs[lo]
    count = cc[hi] - cc[lo]
    with np.errstate(invalid="ignore", divide="ignore"):
        out = total / count
    out[count < min_periods] = np.nan
    return out


def group_cumsum(values: np.ndarray, group_ids: np.ndarray) -> np.ndarray:
    """Cumulative sum that restarts whenever group_ids changes (group_ids must be contiguous)."""
    v = np.nan_to_num(np.asarray(values, dtype=float))
    starts = group_starts(group_ids)
    cs = np.cumsum(v)
    start_idx = group_start_index(starts)
    offset = np.where(start_idx > 0, cs[start_idx - 1], 0.0)
    offset[start_idx == 0] = 0.0
    return cs - offset


def group_ffill(values: np.ndarray, group_ids: np.ndarray) -> np.ndarray:
    """Forward fill NaNs within contiguous groups."""
    v = np.asarray(values, dtype=float)
    n = len(v)
    idx = np.where(~np.isnan(v), np.arange(n), -1)
    starts = group_starts(group_ids)
    # block forward propagation across group boundaries
    idx = np.where(starts & np.isnan(v), -1, idx)
    last = np.maximum.accumulate(idx)
    start_idx = group_start_index(starts)
    last = np.where(last < start_idx, -1, last)
    out = np.where(last >= 0, v[np.maximum(last, 0)], np.nan)
    return out


def consecutive_count(flag: np.ndarray, starts: np.ndarray) -> np.ndarray:
    """Length of the run of True values ending at each row (resets at False and at series starts)."""
    flag = np.asarray(flag, dtype=bool)
    reset_ids = np.cumsum(starts | ~flag)
    return group_cumsum(flag.astype(float), reset_ids)
