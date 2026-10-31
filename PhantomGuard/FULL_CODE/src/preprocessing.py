"""Build a clean daily SKU-store panel.

Rules:
* one row per (store, sku, date) over the full date range; missing sales stay NaN with
  sales_observed=False (never converted to zero);
* negative / unparseable inventory becomes NaN and the row is not eligible;
* receipts are only *inferred* from recorded stock changes and labelled as such;
* no assortment or stock-movement data is invented.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from .utils import consecutive_count, get_logger, group_shift, group_starts

log = get_logger()
KEY = ["store_id", "sku_id", "date"]


def _dedupe(df: pd.DataFrame, value_col: str, policy: str) -> pd.DataFrame:
    df = df.copy()
    df[value_col] = pd.to_numeric(df[value_col], errors="coerce")
    df = df.dropna(subset=["date"])
    if policy == "mean":
        return df.groupby(KEY, as_index=False)[value_col].mean()
    keep = "last" if policy == "last" else "first"
    return df.drop_duplicates(KEY, keep=keep)[KEY + [value_col]]


def expand_promotions(promos: pd.DataFrame | None, store_ids, d0, d1) -> pd.DataFrame:
    cols = KEY + ["discount_pct"]
    if promos is None or promos.empty:
        return pd.DataFrame(columns=cols)
    p = promos.copy()
    if "date" in p.columns and "start_date" not in p.columns:
        p["start_date"] = p["date"]
        p["end_date"] = p["date"]
    p = p.dropna(subset=["start_date", "end_date"])
    p = p[p["end_date"] >= p["start_date"]]
    if "discount_pct" not in p.columns:
        p["discount_pct"] = np.nan
    if "store_id" not in p.columns:
        p["store_id"] = np.nan
    all_store = p["store_id"].isna() | p["store_id"].isin(["", "ALL", "nan", "None"])
    chain = p[all_store].drop(columns="store_id").merge(pd.DataFrame({"store_id": list(store_ids)}), how="cross")
    p = pd.concat([p[~all_store], chain], ignore_index=True)
    p["start_date"] = p["start_date"].clip(lower=d0)
    p["end_date"] = p["end_date"].clip(upper=d1)
    p = p[p["end_date"] >= p["start_date"]]
    lengths = (p["end_date"] - p["start_date"]).dt.days.to_numpy() + 1
    rep = p.loc[p.index.repeat(lengths)].copy()
    offsets = np.concatenate([np.arange(n) for n in lengths]) if len(lengths) else np.array([], int)
    rep["date"] = rep["start_date"] + pd.to_timedelta(offsets, unit="D")
    out = rep.groupby(KEY, as_index=False)["discount_pct"].max()
    return out


def derive_stock_columns(panel: pd.DataFrame, cfg: dict) -> pd.DataFrame:
    """Opening stock, inferred receipts and unchanged-stock runs from recorded stock (in place).
    The panel must be sorted by series_id, date on a complete daily grid."""
    starts = group_starts(panel["series_id"].to_numpy())
    on_hand = panel["on_hand"].to_numpy(dtype=float)
    sold = panel["units_sold"].to_numpy(dtype=float)
    prev = group_shift(on_hand, starts, 1)
    panel["on_hand_prev"] = prev
    if cfg["dataset"].get("inventory_timing", "end_of_day") == "end_of_day":
        # receipt_est = closing - opening + sold, where opening = previous closing
        panel["opening_stock"] = prev
        receipt = on_hand - prev + np.nan_to_num(sold)
    else:
        # start_of_day: the value is the opening stock; next day's opening closes this day
        nxt = np.full(len(on_hand), np.nan)
        nxt[:-1] = on_hand[1:]
        nxt[np.r_[starts[1:], True]] = np.nan
        panel["opening_stock"] = on_hand
        receipt = nxt - on_hand + np.nan_to_num(sold)
    panel["inferred_receipt"] = np.where(np.isnan(receipt), np.nan, np.maximum(receipt, 0))
    panel["inferred_receipt_flag"] = panel["inferred_receipt"].fillna(0) > 0
    panel["stock_unchanged"] = (on_hand == prev) & ~np.isnan(prev)
    panel["stock_unchanged_days"] = consecutive_count(panel["stock_unchanged"].to_numpy(), starts)
    panel["unexplained_drop"] = np.where(np.isnan(receipt), np.nan, np.minimum(receipt, 0) * -1)
    return panel


def build_panel(tables: dict, cfg: dict) -> pd.DataFrame:
    policy = cfg["dataset"].get("duplicate_policy", "first")
    sales = _dedupe(tables["sales"], "units_sold", policy)
    inv = _dedupe(tables["inventory"], "on_hand", policy)
    # Keep optional on_promo from the official combined panel (aligned row order before dedupe).
    on_promo_map = None
    if "on_promo" in tables["sales"].columns:
        op = tables["sales"][["store_id", "sku_id", "date", "on_promo"]].copy()
        op["on_promo"] = pd.to_numeric(op["on_promo"], errors="coerce").fillna(0).astype(np.int8)
        on_promo_map = op.drop_duplicates(KEY, keep="first")

    d0 = min(sales["date"].min(), inv["date"].min())
    d1 = max(sales["date"].max(), inv["date"].max())
    dates = pd.date_range(d0, d1, freq="D")
    want_complete = bool(cfg["dataset"].get("complete_daily_panel") or tables.get("_complete_panel"))
    used_complete = False

    if want_complete and len(sales) == len(inv):
        # Official TalentAP parquet is already a full store×SKU×day grid — avoid rebuilding it.
        panel = sales.merge(inv, on=KEY, how="inner", copy=False)
        if len(panel) != len(sales):
            log.warning(
                "complete_daily_panel set but sales/inventory keys differ after dedupe; "
                "falling back to full grid rebuild"
            )
        else:
            series = (
                panel[["store_id", "sku_id"]]
                .drop_duplicates()
                .sort_values(["store_id", "sku_id"])
                .reset_index(drop=True)
            )
            n_s, n_d = len(series), len(dates)
            sid = series.reset_index().rename(columns={"index": "series_id"})
            panel = panel.merge(sid, on=["store_id", "sku_id"], how="left")
            panel = panel.sort_values(["series_id", "date"], kind="stable").reset_index(drop=True)
            panel["series_id"] = panel["series_id"].astype(np.int32)
            used_complete = True

    if not used_complete:
        series = (
            pd.concat([sales[["store_id", "sku_id"]], inv[["store_id", "sku_id"]]])
            .drop_duplicates()
            .sort_values(["store_id", "sku_id"])
            .reset_index(drop=True)
        )
        n_s, n_d = len(series), len(dates)
        panel = pd.DataFrame(
            {
                "store_id": np.repeat(series["store_id"].to_numpy(), n_d),
                "sku_id": np.repeat(series["sku_id"].to_numpy(), n_d),
                "date": np.tile(dates.to_numpy(), n_s),
            }
        )
        panel = panel.merge(sales, on=KEY, how="left").merge(inv, on=KEY, how="left")
        panel["series_id"] = np.repeat(np.arange(n_s), n_d).astype(np.int32)

    panel["sales_observed"] = panel["units_sold"].notna() & (panel["units_sold"] >= 0)
    panel.loc[~panel["sales_observed"], "units_sold"] = np.nan
    panel["inventory_valid"] = panel["on_hand"].notna() & (panel["on_hand"] >= 0)
    panel.loc[~panel["inventory_valid"], "on_hand"] = np.nan
    derive_stock_columns(panel, cfg)

    # promotions and holidays
    # Official panel already carries on_promo; prefer that over expanding the calendar to
    # daily rows (which can use several GB on the full TalentAP set).
    if on_promo_map is not None and used_complete:
        panel = panel.merge(on_promo_map, on=KEY, how="left")
        from_flag = panel["on_promo"].fillna(0).astype(bool)
        panel["promo_flag"] = from_flag
        panel["discount_pct"] = np.where(from_flag, 0.15, 0.0)
        panel = panel.drop(columns=["on_promo"])
        log.info("Using on_promo from complete panel for promo_flag (calendar not day-expanded)")
    else:
        promo = expand_promotions(tables.get("promotions"), series["store_id"].unique(), d0, d1)
        panel = panel.merge(promo, on=KEY, how="left")
        if on_promo_map is not None:
            panel = panel.merge(on_promo_map, on=KEY, how="left")
            from_flag = panel["on_promo"].fillna(0).astype(bool)
            panel["promo_flag"] = panel["discount_pct"].notna() | from_flag
            miss = panel["discount_pct"].isna()
            panel.loc[miss & from_flag, "discount_pct"] = 0.15
            panel["discount_pct"] = panel["discount_pct"].fillna(0.0)
            panel = panel.drop(columns=["on_promo"])
        else:
            panel["promo_flag"] = panel["discount_pct"].notna()
            panel["discount_pct"] = panel["discount_pct"].fillna(0.0)
    hol = tables.get("holidays")
    hol_dates = set(pd.to_datetime(hol["date"]).dropna()) if hol is not None else set()
    hol_idx = pd.DatetimeIndex(sorted(hol_dates))
    day = pd.DataFrame({"date": dates})
    day["holiday_flag"] = day["date"].isin(hol_idx)
    day["pre_holiday_flag"] = (day["date"] + pd.Timedelta(days=1)).isin(hol_idx) & ~day["holiday_flag"]
    day["dow"] = day["date"].dt.dayofweek.astype(np.int8)
    day["month"] = day["date"].dt.month.astype(np.int8)
    day["doy"] = day["date"].dt.dayofyear.astype(np.int16)
    panel = panel.merge(day, on="date", how="left")

    # master data (optional)
    products = tables.get("products")
    if products is not None:
        cols = [
            c
            for c in ("sku_id", "product_name", "brand", "category", "subcategory", "pack_size", "unit_price")
            if c in products.columns
        ]
        panel = panel.merge(products[cols].drop_duplicates("sku_id"), on="sku_id", how="left")
    for c, default in (("product_name", None), ("category", "Unknown"), ("unit_price", np.nan)):
        if c not in panel.columns:
            panel[c] = default
    panel["product_name"] = panel["product_name"].fillna(panel["sku_id"])
    panel["category"] = panel["category"].fillna("Unknown")
    stores = tables.get("stores")
    if stores is not None:
        cols = [
            c
            for c in ("store_id", "store_name", "format", "city_tier", "size_sqft", "city", "state")
            if c in stores.columns
        ]
        panel = panel.merge(stores[cols].drop_duplicates("store_id"), on="store_id", how="left")
    if "store_name" not in panel.columns:
        panel["store_name"] = panel["store_id"]
    panel["store_name"] = panel["store_name"].fillna(panel["store_id"])

    panel = panel.sort_values(["series_id", "date"], kind="stable").reset_index(drop=True)
    for c in (
        "store_id",
        "sku_id",
        "category",
        "product_name",
        "store_name",
        "brand",
        "subcategory",
        "pack_size",
        "city",
        "state",
        "format",
    ):
        if c in panel.columns:
            panel[c] = panel[c].astype("category")
    log.info(
        "Panel built: %d rows (%d series x %d days); observed sales %.2f%%, valid inventory %.2f%%",
        len(panel),
        n_s,
        n_d,
        100 * panel["sales_observed"].mean(),
        100 * panel["inventory_valid"].mean(),
    )
    return panel
