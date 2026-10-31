"""Same-day limited tail swaps using features only (no public-dev truth).

Shippable cousin of oracle_tail_swap. Caps swaps per store-day. Thresholds are
fixed priors from prior error-map medians — do not grid-search on public-dev.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import numpy as np
import pandas as pd

from .protect8_fill import PROTECT_K, TOP_K

DEFAULTS: dict[str, Any] = {
    "enabled": False,
    "protect_k": PROTECT_K,
    "top_k": TOP_K,
    "max_swaps_per_store_day": 2,
    "challenger_rank_hi": 40,
    # Prefer challenger over weak in-list row when all margins hold
    "min_surprise_margin": 0.15,
    "min_streak_margin": 1,
    "min_risk_ratio": 0.92,
    # Only consider weak in-list rows that look like short-zero noise
    "weak_max_streak": 2,
    "weak_max_surprise": 0.70,
}


def _cfg(block: Mapping[str, Any] | None) -> dict[str, Any]:
    return {**DEFAULTS, **(block or {})}


def _num(s: pd.Series) -> np.ndarray:
    return pd.to_numeric(s, errors="coerce").to_numpy(dtype=float)


def feature_limited_tail_swap(
    alerts: pd.DataFrame,
    candidates: pd.DataFrame,
    swap_cfg: Mapping[str, Any] | None = None,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Swap weak short-zero ranks (protect_k+1..top_k) with stronger ranks top_k+1..hi.

    Uses surprise / streak / risk margins only — never labels.
    """
    cfg = _cfg(swap_cfg)
    protect_k = int(cfg["protect_k"])
    top_k = int(cfg["top_k"])
    rank_hi = int(cfg["challenger_rank_hi"])
    max_swaps = int(cfg["max_swaps_per_store_day"])

    a = alerts.copy()
    a["date"] = pd.to_datetime(a["date"])
    a["store_id"] = a["store_id"].astype(str)
    a["sku_id"] = a["sku_id"].astype(str)
    a["rank"] = pd.to_numeric(a["rank"], errors="coerce")

    c = candidates.copy()
    c["date"] = pd.to_datetime(c["date"])
    c["store_id"] = c["store_id"].astype(str)
    c["sku_id"] = c["sku_id"].astype(str)
    if "risk_score" not in c.columns and "score" in c.columns:
        c["risk_score"] = pd.to_numeric(c["score"], errors="coerce")
    # Prefer precomputed candidate ranks; else rank within store-day
    if "cand_rank" not in c.columns:
        if "rank" in c.columns and c["rank"].notna().any() and float(c["rank"].max()) > top_k:
            c["cand_rank"] = pd.to_numeric(c["rank"], errors="coerce")
        else:
            c["cand_rank"] = c.groupby(["date", "store_id"])["risk_score"].rank(
                ascending=False, method="first"
            )

    n_swaps = 0
    n_days_touched = 0
    rows: list[pd.DataFrame] = []

    keys = set(zip(a.loc[a["rank"].notna(), "date"], a.loc[a["rank"].notna(), "store_id"], strict=False))
    for date, store in sorted(keys, key=lambda x: (str(x[0]), x[1])):
        g = a[(a["date"] == date) & (a["store_id"] == store)].sort_values("rank").copy()
        head = g[g["rank"] <= protect_k]
        tail = g[(g["rank"] > protect_k) & (g["rank"] <= top_k)].copy()
        if tail.empty:
            rows.append(g)
            continue

        pool = c[(c["date"] == date) & (c["store_id"] == store)].copy()
        used = set(g["sku_id"])
        pool = pool[~pool["sku_id"].isin(used)]
        pool = pool[(pool["cand_rank"] > top_k) & (pool["cand_rank"] <= rank_hi)]
        if pool.empty:
            rows.append(g)
            continue

        # Weakest short-zero-looking rows first (prefer drop low risk among weak)
        streak = _num(tail["zero_streak"]) if "zero_streak" in tail.columns else np.full(len(tail), np.nan)
        surpr = _num(tail["surprise"]) if "surprise" in tail.columns else np.full(len(tail), np.nan)
        weak_mask = (
            np.isfinite(streak)
            & (streak <= float(cfg["weak_max_streak"]))
            & ((~np.isfinite(surpr)) | (surpr <= float(cfg["weak_max_surprise"])))
        )
        weak = tail.loc[weak_mask].copy()
        if weak.empty:
            rows.append(g)
            continue
        if "risk_score" in weak.columns:
            weak = weak.sort_values("risk_score", ascending=True, na_position="first")
        else:
            weak = weak.sort_values("rank", ascending=False)

        pool = pool.sort_values("risk_score", ascending=False)
        swaps_left = max_swaps
        drop_ids: set[str] = set()
        add_parts: list[pd.DataFrame] = []

        for _, wrow in weak.iterrows():
            if swaps_left <= 0 or pool.empty:
                break
            w_sku = str(wrow["sku_id"])
            w_sur = float(wrow["surprise"]) if "surprise" in wrow.index and pd.notna(wrow["surprise"]) else np.nan
            w_st = float(wrow["zero_streak"]) if "zero_streak" in wrow.index and pd.notna(wrow["zero_streak"]) else np.nan
            w_risk = float(wrow["risk_score"]) if "risk_score" in wrow.index and pd.notna(wrow.get("risk_score")) else np.nan

            best_i = None
            for i, crow in pool.iterrows():
                c_sur = float(crow["surprise"]) if "surprise" in crow.index and pd.notna(crow["surprise"]) else np.nan
                c_st = float(crow["zero_streak"]) if "zero_streak" in crow.index and pd.notna(crow["zero_streak"]) else np.nan
                c_risk = float(crow["risk_score"]) if pd.notna(crow.get("risk_score")) else np.nan
                if not (np.isfinite(c_sur) and np.isfinite(w_sur)):
                    continue
                if c_sur < w_sur + float(cfg["min_surprise_margin"]):
                    continue
                if not (np.isfinite(c_st) and np.isfinite(w_st)):
                    continue
                if c_st < w_st + float(cfg["min_streak_margin"]):
                    continue
                if np.isfinite(c_risk) and np.isfinite(w_risk) and w_risk > 0:
                    if c_risk < w_risk * float(cfg["min_risk_ratio"]):
                        continue
                best_i = i
                break

            if best_i is None:
                continue
            add = pool.loc[[best_i]].copy()
            add["reasons"] = "feature_tail_swap"
            add["list_source"] = "feature_tail_swap"
            drop_ids.add(w_sku)
            add_parts.append(add)
            pool = pool.drop(index=best_i)
            swaps_left -= 1
            n_swaps += 1

        if drop_ids:
            n_days_touched += 1
            keep_tail = tail[~tail["sku_id"].isin(drop_ids)]
            new_tail = pd.concat([keep_tail, *add_parts], ignore_index=True, sort=False)
            part = pd.concat([head, new_tail], ignore_index=True, sort=False)
            part = part.copy()
            part["rank"] = range(1, len(part) + 1)
            rows.append(part)
        else:
            rows.append(g)

    if not rows:
        return pd.DataFrame(), {"n_swaps": 0, "n_store_days_touched": 0}
    out = pd.concat(rows, ignore_index=True, sort=False)
    out = out.sort_values(["date", "store_id", "rank"], kind="mergesort").reset_index(drop=True)
    meta = {
        "n_swaps": int(n_swaps),
        "n_store_days_touched": int(n_days_touched),
        "max_swaps_per_store_day": max_swaps,
        "cfg": {
            k: cfg[k]
            for k in (
                "min_surprise_margin",
                "min_streak_margin",
                "min_risk_ratio",
                "weak_max_streak",
                "weak_max_surprise",
                "challenger_rank_hi",
            )
        },
    }
    return out, meta
