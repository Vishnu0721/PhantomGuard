"""Injection-trained pairwise tail swaps (Phase 1 toward ~80%).

Trains on injection labels only. Applies without public-dev truth.
Caps swaps per store-day; freezes Top-protect_k.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from .protect8_fill import PROTECT_K, TOP_K, protect8_set_mismatches

PAIR_BASE_FEATURES = [
    "risk_score",
    "surprise",
    "zero_streak",
    "base_rate",
    "expected_units_in_streak",
    "peer_ratio_7",
    "stock_unchanged_days",
]

DEFAULTS: dict[str, Any] = {
    "protect_k": PROTECT_K,
    "top_k": TOP_K,
    "challenger_rank_hi": 40,
    "max_swaps_per_store_day": 2,
    "decision_threshold": 0.55,
    "min_train_pairs": 200,
    "random_seed": 42,
}


def _cfg(block: Mapping[str, Any] | None) -> dict[str, Any]:
    return {**DEFAULTS, **(block or {})}


def _feat_cols(df: pd.DataFrame) -> list[str]:
    return [c for c in PAIR_BASE_FEATURES if c in df.columns]


def _row_feat(row: pd.Series, cols: list[str]) -> np.ndarray:
    return np.array([float(row[c]) if pd.notna(row.get(c)) else 0.0 for c in cols], dtype=float)


def build_pairwise_training_rows(
    candidates: pd.DataFrame,
    *,
    protect_k: int = PROTECT_K,
    top_k: int = TOP_K,
    rank_hi: int = 40,
) -> tuple[np.ndarray, np.ndarray, list[str]]:
    """Build (challenger - weak) feature diffs labeled by injection.

    y=1: challenger is injection-positive and weak is not (should prefer swap).
    y=0: weak is injection-positive and challenger is not (should not swap).
    """
    if "inj_label" not in candidates.columns:
        raise ValueError("candidates need inj_label")
    if "cand_rank" not in candidates.columns:
        c = candidates.copy()
        c["cand_rank"] = c.groupby(["date", "store_id"])["risk_score"].rank(ascending=False, method="first")
    else:
        c = candidates
    cols = _feat_cols(c)
    if not cols:
        raise ValueError("no pairwise features available")

    xs: list[np.ndarray] = []
    ys: list[int] = []
    for (_, _), g in c.groupby(["date", "store_id"]):
        g = g.copy()
        weak = g[(g["cand_rank"] > protect_k) & (g["cand_rank"] <= top_k) & (g["inj_label"] == 0)]
        good_out = g[(g["cand_rank"] > top_k) & (g["cand_rank"] <= rank_hi) & (g["inj_label"] == 1)]
        good_in = g[(g["cand_rank"] > protect_k) & (g["cand_rank"] <= top_k) & (g["inj_label"] == 1)]
        bad_out = g[(g["cand_rank"] > top_k) & (g["cand_rank"] <= rank_hi) & (g["inj_label"] == 0)]
        # Cap per store-day to keep training tractable
        weak_s = weak.head(6)
        good_out_s = good_out.head(6)
        good_in_s = good_in.head(6)
        bad_out_s = bad_out.head(4)
        for _, w in weak_s.iterrows():
            wf = _row_feat(w, cols)
            for _, ch in good_out_s.iterrows():
                xs.append(_row_feat(ch, cols) - wf)
                ys.append(1)
        for _, w in good_in_s.iterrows():
            wf = _row_feat(w, cols)
            for _, ch in bad_out_s.iterrows():
                xs.append(_row_feat(ch, cols) - wf)
                ys.append(0)
    if not xs:
        return np.zeros((0, len(cols))), np.zeros(0, dtype=int), cols
    return np.vstack(xs), np.asarray(ys, dtype=int), cols


def train_pairwise_model(
    X: np.ndarray,
    y: np.ndarray,
    *,
    seed: int = 42,
) -> Any:
    """Small classifier on feature diffs. Prefers LightGBM; falls back to logistic."""
    if len(y) < 10 or int(y.sum()) == 0 or int((1 - y).sum()) == 0:
        raise RuntimeError("pairwise training set too small or single-class")
    try:
        import lightgbm as lgb

        model = lgb.LGBMClassifier(
            n_estimators=80,
            max_depth=4,
            learning_rate=0.05,
            subsample=0.9,
            colsample_bytree=0.9,
            random_state=seed,
            verbose=-1,
        )
        model.fit(X, y)
        model._phantomguard_kind = "pairwise_tail_lgbm"
        return model
    except Exception:
        from sklearn.linear_model import LogisticRegression

        model = LogisticRegression(max_iter=500, random_state=seed)
        model.fit(X, y)
        model._phantomguard_kind = "pairwise_tail_logreg"
        return model


def predict_swap_proba(model: Any, diff: np.ndarray) -> float:
    if hasattr(model, "predict_proba"):
        return float(model.predict_proba(diff.reshape(1, -1))[0, 1])
    return float(model.predict(diff.reshape(1, -1))[0])


def apply_pairwise_tail_swaps(
    alerts: pd.DataFrame,
    candidates: pd.DataFrame,
    model: Any,
    feat_cols: list[str],
    swap_cfg: Mapping[str, Any] | None = None,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    cfg = _cfg(swap_cfg)
    protect_k = int(cfg["protect_k"])
    top_k = int(cfg["top_k"])
    rank_hi = int(cfg["challenger_rank_hi"])
    max_swaps = int(cfg["max_swaps_per_store_day"])
    thr = float(cfg["decision_threshold"])

    a = alerts.copy()
    a["date"] = pd.to_datetime(a["date"])
    a["store_id"] = a["store_id"].astype(str)
    a["sku_id"] = a["sku_id"].astype(str)
    a["rank"] = pd.to_numeric(a["rank"], errors="coerce")

    c = candidates.copy()
    c["date"] = pd.to_datetime(c["date"])
    c["store_id"] = c["store_id"].astype(str)
    c["sku_id"] = c["sku_id"].astype(str)
    if "cand_rank" not in c.columns:
        c["cand_rank"] = c.groupby(["date", "store_id"])["risk_score"].rank(ascending=False, method="first")

    n_swaps = 0
    n_days = 0
    rows: list[pd.DataFrame] = []
    keys = set(zip(a.loc[a["rank"].notna(), "date"], a.loc[a["rank"].notna(), "store_id"], strict=False))
    for date, store in sorted(keys, key=lambda x: (str(x[0]), x[1])):
        g = a[(a["date"] == date) & (a["store_id"] == store)].sort_values("rank").copy()
        head = g[g["rank"] <= protect_k]
        tail = g[(g["rank"] > protect_k) & (g["rank"] <= top_k)].copy()
        pool = c[(c["date"] == date) & (c["store_id"] == store)].copy()
        used = set(g["sku_id"])
        pool = pool[~pool["sku_id"].isin(used)]
        pool = pool[(pool["cand_rank"] > top_k) & (pool["cand_rank"] <= rank_hi)]
        if tail.empty or pool.empty:
            rows.append(g)
            continue

        # Prefer swapping lowest-risk short-looking tail rows first
        if "risk_score" in tail.columns:
            weak_order = tail.sort_values("risk_score", ascending=True)
        else:
            weak_order = tail.sort_values("rank", ascending=False)

        pool = pool.sort_values("risk_score", ascending=False)
        drop_ids: set[str] = set()
        add_parts: list[pd.DataFrame] = []
        swaps_left = max_swaps

        for _, wrow in weak_order.iterrows():
            if swaps_left <= 0 or pool.empty:
                break
            wf = _row_feat(wrow, feat_cols)
            best_i = None
            best_p = -1.0
            for i, crow in pool.iterrows():
                diff = _row_feat(crow, feat_cols) - wf
                p = predict_swap_proba(model, diff)
                if p >= thr and p > best_p:
                    best_p = p
                    best_i = i
            if best_i is None:
                continue
            add = pool.loc[[best_i]].copy()
            add["reasons"] = "pairwise_tail_swap"
            add["list_source"] = "pairwise_tail_swap"
            drop_ids.add(str(wrow["sku_id"]))
            add_parts.append(add)
            pool = pool.drop(index=best_i)
            swaps_left -= 1
            n_swaps += 1

        if drop_ids:
            n_days += 1
            keep_tail = tail[~tail["sku_id"].isin(drop_ids)]
            new_tail = pd.concat([keep_tail, *add_parts], ignore_index=True, sort=False)
            part = pd.concat([head, new_tail], ignore_index=True, sort=False)
            part = part.copy()
            part["rank"] = range(1, len(part) + 1)
            rows.append(part)
        else:
            rows.append(g)

    out = pd.concat(rows, ignore_index=True, sort=False) if rows else pd.DataFrame()
    if len(out):
        out = out.sort_values(["date", "store_id", "rank"], kind="mergesort").reset_index(drop=True)
    meta = {
        "n_swaps": int(n_swaps),
        "n_store_days_touched": int(n_days),
        "decision_threshold": thr,
        "max_swaps_per_store_day": max_swaps,
        "feat_cols": feat_cols,
        "protect8_mismatches": protect8_set_mismatches(alerts, out) if len(out) else -1,
    }
    return out, meta


def save_pairwise_bundle(path: Path, model: Any, feat_cols: list[str], meta: dict) -> None:
    path.mkdir(parents=True, exist_ok=True)
    (path / "feat_cols.json").write_text(json.dumps(feat_cols, indent=2) + "\n", encoding="utf-8")
    (path / "meta.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    # Prefer text booster if LightGBM
    try:
        import lightgbm as lgb

        if isinstance(model, lgb.LGBMClassifier):
            model.booster_.save_model(str(path / "pairwise_model.txt"))
            return
    except Exception:
        pass
    import pickle

    (path / "pairwise_model.pkl").write_bytes(pickle.dumps(model))
