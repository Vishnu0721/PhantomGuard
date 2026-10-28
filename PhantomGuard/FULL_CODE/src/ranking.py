"""Top-K ranking per store-day with deterministic tie-breaking.

Order: score (desc) -> estimated value missed (desc) -> sku_id (asc). At most K alerts per store-day;
fewer if fewer candidates exist. Only eligible candidates (positive recorded stock, observed sales,
zero-sale streak) can be ranked.

Two patterns are not local shelf checks, when the columns are present:
- peer_ratio_7 below CHAIN_PEER_MAX: the same item is quiet in other stores (one supply issue)
- store_zero_share at or above STORE_SILENT_SHARE: the store itself is silent
STORE_SILENT_SHARE matches configs/*/closure.zero_share_threshold. Rows without those columns
are ranked exactly as before.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

# Same cut cause_analysis uses for a chain-wide hint. Below this, peers are not selling either.
CHAIN_PEER_MAX = 0.4
# Same cut as closure.zero_share_threshold. A store this quiet is not given a shelf list.
STORE_SILENT_SHARE = 0.7

BASE_COLS = ["date", "store_id", "store_name", "city", "state", "format", "sku_id", "product_name", "brand", "category",
             "subcategory", "pack_size", "unit_price", "on_hand", "units_sold",
             "zero_streak", "streak_start_date", "expected_units", "expected_units_in_streak", "surprise",
             "base_rate", "velocity_band", "peer_ratio_7", "store_zero_share", "trend_ratio",
             "stock_unchanged_days", "days_since_receipt", "receipt_before_streak", "promo_days_in_streak",
             "holiday_in_streak", "days_of_cover", "est_value_missed", "split"]


def shelf_mask(df: pd.DataFrame) -> pd.Series:
    """True for rows that stay on a store's shelf-check list."""
    keep = pd.Series(True, index=df.index)
    if "peer_ratio_7" in df.columns:
        peer = pd.to_numeric(df["peer_ratio_7"], errors="coerce")
        keep &= ~(peer.notna() & (peer < CHAIN_PEER_MAX))
    if "store_zero_share" in df.columns:
        share = pd.to_numeric(df["store_zero_share"], errors="coerce")
        keep &= ~(share.notna() & (share >= STORE_SILENT_SHARE))
    return keep


def chain_supply_table(p: pd.DataFrame, detector: str) -> pd.DataFrame:
    """One row per item-day that is quiet across other stores. Not a per-store shelf check."""
    score_col = f"score_{detector}"
    empty = pd.DataFrame(columns=["date", "sku_id", "product_name", "category", "n_stores",
                                  "peer_ratio_7", "score"])
    if "peer_ratio_7" not in p.columns or score_col not in p.columns or "candidate" not in p.columns:
        return empty
    peer = pd.to_numeric(p["peer_ratio_7"], errors="coerce")
    score = pd.to_numeric(p[score_col], errors="coerce")
    mask = p["candidate"].fillna(False).to_numpy() & peer.notna().to_numpy() & (peer.to_numpy() < CHAIN_PEER_MAX)
    mask &= np.isfinite(score.to_numpy(dtype=float))
    if "store_id" not in p.columns:
        return empty
    cols = [c for c in ("date", "sku_id", "store_id", "product_name", "category", "peer_ratio_7", score_col)
            if c in p.columns]
    c = p.loc[mask, cols].copy()
    if c.empty:
        return empty
    c["sku_id"] = c["sku_id"].astype(str)
    c["store_id"] = c["store_id"].astype(str)
    rows = []
    for (date, sku), g in c.groupby(["date", "sku_id"], sort=False):
        rows.append({
            "date": date, "sku_id": sku,
            "product_name": g["product_name"].iloc[0] if "product_name" in g.columns else "",
            "category": g["category"].iloc[0] if "category" in g.columns else "",
            "n_stores": int(g["store_id"].nunique()),
            "peer_ratio_7": float(pd.to_numeric(g["peer_ratio_7"], errors="coerce").median()),
            "score": float(pd.to_numeric(g[score_col], errors="coerce").max()),
        })
    out = pd.DataFrame(rows)
    return out.sort_values(["date", "score", "sku_id"], ascending=[True, False, True],
                           kind="mergesort").reset_index(drop=True)


def rank_top_k(p: pd.DataFrame, detector: str, k: int = 20, dates=None, store_id=None,
               extra_cols: list[str] | None = None) -> pd.DataFrame:
    score_col, risk_col = f"score_{detector}", f"risk_{detector}"
    mask = p["candidate"].to_numpy() & np.isfinite(p[score_col].to_numpy(dtype=float))
    if dates is not None:
        d = pd.to_datetime(pd.Series(np.atleast_1d(dates))).to_numpy()
        mask &= np.isin(p["date"].to_numpy(), d)
    if store_id is not None:
        mask &= (p["store_id"].astype(str) == str(store_id)).to_numpy()
    cols = [c for c in BASE_COLS + (extra_cols or []) if c in p.columns and c not in (score_col, risk_col)]
    c = p.loc[mask, cols + [score_col, risk_col]].copy()
    c = c.rename(columns={score_col: "score", risk_col: "risk_score"})
    if extra_cols and risk_col in extra_cols:
        c[risk_col] = c["risk_score"]
    c["store_id"] = c["store_id"].astype(str)
    c["sku_id"] = c["sku_id"].astype(str)
    c = c.loc[shelf_mask(c)]
    if "est_value_missed" not in c.columns:
        c["est_value_missed"] = 0.0
    c = c.sort_values(["date", "store_id", "score", "est_value_missed", "sku_id"],
                      ascending=[True, True, False, False, True], kind="mergesort")
    c["rank"] = c.groupby(["date", "store_id"]).cumcount() + 1
    c = c[c["rank"] <= k].reset_index(drop=True)
    c["detector"] = detector
    return c
