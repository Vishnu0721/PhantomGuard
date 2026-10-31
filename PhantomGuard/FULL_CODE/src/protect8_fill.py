"""Protect Top-K head from locked alerts; refill remaining slots by supervised score.

Score-only list surgery. Does not retrain. Safe to call under pre70_lock as long as
callers write experiment artifacts only (not official_score_dev) unless gated promote.
"""

from __future__ import annotations

from collections.abc import Callable

import pandas as pd

PROTECT_K = 8
TOP_K = 20


def protect_head_fill(
    alerts: pd.DataFrame,
    candidates: pd.DataFrame,
    *,
    protect_k: int = PROTECT_K,
    top_k: int = TOP_K,
    score_mult_fn: Callable[[pd.DataFrame], pd.DataFrame] | None = None,
    list_source_tail: str = "score_fill",
) -> pd.DataFrame:
    """Keep ranks 1..protect_k from alerts; fill protect_k+1..top_k from candidates by risk_score."""
    if candidates is None or candidates.empty:
        raise RuntimeError("candidates required for protect_head_fill")
    if protect_k < 0 or protect_k > top_k:
        raise ValueError("protect_k must be in [0, top_k]")

    a = alerts.copy()
    a["date"] = pd.to_datetime(a["date"])
    a["store_id"] = a["store_id"].astype(str)
    a["sku_id"] = a["sku_id"].astype(str)
    a["rank"] = pd.to_numeric(a["rank"], errors="coerce")
    head = a[a["rank"].notna() & (a["rank"] <= protect_k)].copy()

    c = candidates.copy()
    if score_mult_fn is not None:
        c = score_mult_fn(c)
    c["date"] = pd.to_datetime(c["date"])
    c["store_id"] = c["store_id"].astype(str)
    c["sku_id"] = c["sku_id"].astype(str)
    if "risk_score" not in c.columns:
        if "score" in c.columns:
            c["risk_score"] = pd.to_numeric(c["score"], errors="coerce")
        else:
            raise RuntimeError("candidates need risk_score or score")

    rows: list[pd.DataFrame] = []
    keys = set(zip(head["date"], head["store_id"], strict=False)) | set(
        zip(c["date"], c["store_id"], strict=False)
    )
    for date, store in sorted(keys, key=lambda x: (str(x[0]), x[1])):
        h = head[(head["date"] == date) & (head["store_id"] == store)].sort_values("rank")
        protected = set(h["sku_id"].tolist())
        pool = c[(c["date"] == date) & (c["store_id"] == store)].copy()
        pool = pool[~pool["sku_id"].isin(protected)]
        pool = pool.sort_values("risk_score", ascending=False)
        need = int(top_k) - len(h)
        tail = pool.head(max(need, 0)).copy()
        h = h.copy()
        if len(h):
            h["rank"] = range(1, len(h) + 1)
            h["list_source"] = "protected_head"
            if "risk_score" not in h.columns and "score" in h.columns:
                h["risk_score"] = h["score"]
        if len(tail):
            tail["rank"] = range(len(h) + 1, len(h) + 1 + len(tail))
            tail["list_source"] = list_source_tail
            if "reasons" not in tail.columns:
                tail["reasons"] = list_source_tail
            part = pd.concat([h, tail], ignore_index=True, sort=False) if len(h) else tail
        else:
            part = h
        if part is None or len(part) == 0:
            continue
        rows.append(part)

    if not rows:
        return pd.DataFrame()
    out = pd.concat(rows, ignore_index=True, sort=False)
    return out.sort_values(["date", "store_id", "rank"], kind="mergesort").reset_index(drop=True)


def protect8_set_mismatches(
    baseline_alerts: pd.DataFrame,
    merged: pd.DataFrame,
    *,
    protect_k: int = PROTECT_K,
) -> int:
    """Count store-days whose Top-protect_k SKU sets differ from baseline."""
    b = baseline_alerts.copy()
    m = merged.copy()
    for df in (b, m):
        df["date"] = pd.to_datetime(df["date"])
        df["store_id"] = df["store_id"].astype(str)
        df["sku_id"] = df["sku_id"].astype(str)
        df["rank"] = pd.to_numeric(df["rank"], errors="coerce")
    base_h = b[b["rank"].notna() & (b["rank"] <= protect_k)]
    new_h = m[m["rank"].notna() & (m["rank"] <= protect_k)]
    base_sets = {
        (pd.Timestamp(d), str(s)): set(g["sku_id"])
        for (d, s), g in base_h.groupby(["date", "store_id"])
    }
    new_sets = {
        (pd.Timestamp(d), str(s)): set(g["sku_id"])
        for (d, s), g in new_h.groupby(["date", "store_id"])
    }
    return sum(1 for k, skus in base_sets.items() if new_sets.get(k, set()) != skus)
