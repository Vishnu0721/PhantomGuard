"""Top-K ranking per store-day with deterministic tie-breaking.

Order: score (desc) -> estimated value missed (desc) -> sku_id (asc). At most K alerts per store-day;
fewer if fewer candidates exist. Only eligible candidates (positive recorded stock, observed sales,
zero-sale streak) can be ranked.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

BASE_COLS = ["date", "store_id", "store_name", "city", "format", "sku_id", "product_name", "brand", "category",
             "subcategory", "pack_size", "unit_price", "on_hand", "units_sold",
             "zero_streak", "streak_start_date", "expected_units", "expected_units_in_streak", "surprise",
             "base_rate", "velocity_band", "peer_ratio_7", "store_zero_share", "trend_ratio",
             "stock_unchanged_days", "days_since_receipt", "receipt_before_streak", "promo_days_in_streak",
             "holiday_in_streak", "days_of_cover", "est_value_missed", "split"]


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
    c = c.sort_values(["date", "store_id", "score", "est_value_missed", "sku_id"],
                      ascending=[True, True, False, False, True], kind="mergesort")
    c["rank"] = c.groupby(["date", "store_id"]).cumcount() + 1
    c = c[c["rank"] <= k].reset_index(drop=True)
    c["detector"] = detector
    return c
