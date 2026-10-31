"""Attach injection episode labels onto candidate/alert rows (no public-dev truth)."""

from __future__ import annotations

from pathlib import Path

import pandas as pd


def load_injected_episodes(path: Path | str) -> pd.DataFrame:
    ep = pd.read_csv(path)
    ep["start_date"] = pd.to_datetime(ep["start_date"])
    ep["end_date"] = pd.to_datetime(ep["end_date"])
    ep["store_id"] = ep["store_id"].astype(str)
    ep["sku_id"] = ep["sku_id"].astype(str)
    if "window" not in ep.columns:
        ep["window"] = "unknown"
    return ep


def injection_keyset(episodes: pd.DataFrame, *, windows: set[str] | None = None) -> set[tuple]:
    """(date, store_id, sku_id) keys covered by injection episodes."""
    ep = episodes
    if windows is not None:
        ep = ep[ep["window"].astype(str).isin(windows)]
    keys: set[tuple] = set()
    for r in ep.itertuples(index=False):
        store = str(r.store_id)
        sku = str(r.sku_id)
        for d in pd.date_range(r.start_date, r.end_date, freq="D"):
            keys.add((pd.Timestamp(d), store, sku))
    return keys


def attach_injection_labels(
    df: pd.DataFrame,
    episodes: pd.DataFrame,
    *,
    windows: set[str] | None = None,
    col: str = "inj_label",
) -> pd.DataFrame:
    """Return copy with binary inj_label from episode coverage."""
    out = df.copy()
    out["date"] = pd.to_datetime(out["date"])
    out["store_id"] = out["store_id"].astype(str)
    out["sku_id"] = out["sku_id"].astype(str)
    keys = injection_keyset(episodes, windows=windows)
    out[col] = [
        1 if (pd.Timestamp(d), str(s), str(k)) in keys else 0
        for d, s, k in zip(out["date"], out["store_id"], out["sku_id"], strict=False)
    ]
    return out
