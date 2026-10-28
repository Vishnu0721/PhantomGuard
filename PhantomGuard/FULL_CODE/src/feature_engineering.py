"""Transparent anomaly features for every SKU-store-day. Uses sales, recorded stock, promotions,
calendar and master data only; never labels."""
from __future__ import annotations

import numpy as np
import pandas as pd

from .demand_forecasting import add_history, apply_demand
from .utils import get_logger, group_cumsum, group_starts, rolling_sum

log = get_logger()

MODEL_FEATURES = [
    "zero_streak", "log_surprise", "surprise", "expected_units_in_streak", "base_rate", "p_zero_today",
    "on_hand", "days_of_cover", "stock_unchanged_days", "days_since_receipt", "promo_days_in_streak",
    "holiday_in_streak", "peer_ratio_7", "store_zero_share", "trend_ratio", "receipt_before_streak",
    "discount_pct", "dow", "velocity_code",
]


def split_of(dates: pd.Series, cfg: dict) -> np.ndarray:
    tr = np.datetime64(pd.Timestamp(cfg["splits"]["train_end"]))
    va = np.datetime64(pd.Timestamp(cfg["splits"]["val_end"]))
    te = np.datetime64(pd.Timestamp(cfg["splits"]["test_end"]))
    d = dates.to_numpy()
    return np.select([d <= tr, d <= va, d <= te], ["train", "val", "test"], default="after")


def add_features(p: pd.DataFrame, cfg: dict) -> pd.DataFrame:
    starts = group_starts(p["series_id"].to_numpy())
    reset_ids = p["_reset_id"].to_numpy()
    zero = p["zero_sale"].to_numpy()
    anchor = p["_anchor"].to_numpy()
    units = np.where(p["sales_observed"].to_numpy(), p["units_sold"].to_numpy(dtype=float), 0.0)
    expected = p["expected_units"].to_numpy()

    # leave-one-out peer ratio: is the same SKU selling as expected in the other stores?
    u7 = rolling_sum(units, starts, 7)
    e7 = rolling_sum(expected, starts, 7)
    tmp = pd.DataFrame({"sku_id": p["sku_id"].to_numpy(), "date": p["date"].to_numpy(), "u7": u7, "e7": e7})
    tot = tmp.groupby(["sku_id", "date"], observed=True)[["u7", "e7"]].transform("sum")
    cnt = tmp.groupby(["sku_id", "date"], observed=True)["u7"].transform("size").to_numpy()
    peer_u = tot["u7"].to_numpy() - u7
    peer_e = tot["e7"].to_numpy() - e7
    with np.errstate(divide="ignore", invalid="ignore"):
        peer = np.where((cnt > 1) & (peer_e >= 0.5), peer_u / peer_e, np.nan)
    p["peer_ratio_7"] = np.clip(peer, 0, 5)
    with np.errstate(divide="ignore", invalid="ignore"):
        p["recent_ratio_7"] = np.where(e7 > 0.5, u7 / e7, np.nan)

    b28 = p["base_rate_28"].to_numpy()
    b56 = p["base_rate_live"].to_numpy()
    with np.errstate(divide="ignore", invalid="ignore"):
        trend = b28[anchor] / b56[anchor]
    p["trend_ratio"] = np.clip(np.where(np.isfinite(trend), trend, 1.0), 0, 5)

    base = np.nan_to_num(p["base_rate"].to_numpy())
    on_hand = p["on_hand"].to_numpy(dtype=float)
    p["days_of_cover"] = np.clip(on_hand / np.maximum(base, 0.01), 0, 365)
    p["promo_days_in_streak"] = group_cumsum(zero & p["promo_flag"].to_numpy(), reset_ids)
    p["holiday_in_streak"] = group_cumsum(zero & (p["holiday_flag"].to_numpy() | p["pre_holiday_flag"].to_numpy()),
                                          reset_ids)
    rec = p["inferred_receipt"].fillna(0).to_numpy()
    # was there a recorded receipt within 7 days before the streak began? (possible receiving error)
    rec7 = rolling_sum((rec > 0).astype(float), starts, 7)
    p["receipt_before_streak"] = np.where(p["zero_streak"].to_numpy() > 0, rec7[np.maximum(anchor - 1, 0)] > 0, False)
    p["log_surprise"] = np.log1p(p["surprise"].to_numpy())
    p["velocity_code"] = pd.Categorical(p["velocity_band"], categories=["slow", "medium", "fast"]).codes
    price = p["unit_price"].to_numpy(dtype=float)
    p["est_value_missed"] = p["expected_units_in_streak"].to_numpy() * np.where(np.isnan(price), 1.0, price)
    p["expected_daily"] = expected

    warm = p["date"].min() + pd.Timedelta(days=int(cfg["splits"]["warmup_days"]))
    el = cfg["eligibility"]
    eligible = p["inventory_valid"].to_numpy() & (np.nan_to_num(on_hand) >= float(el["min_on_hand"]))
    if el.get("require_sales_observed", True):
        eligible &= p["sales_observed"].to_numpy()
    eligible &= ~p["closure_flag"].to_numpy() & (p["date"].to_numpy() >= np.datetime64(warm)) & ~p["low_history"].to_numpy()
    p["eligible"] = eligible
    p["candidate"] = eligible & (p["zero_streak"].to_numpy() >= int(el["candidate_min_zero_streak"]))
    p["split"] = split_of(p["date"], cfg)
    return p


def build_features(panel: pd.DataFrame, cfg: dict, demand_state: dict | None = None):
    """Return (feature panel, demand_state). Fits demand models when demand_state is None."""
    from .demand_forecasting import fit_demand
    p = add_history(panel.copy(), cfg)
    if demand_state is None:
        demand_state = fit_demand(p, cfg)
    p = apply_demand(p, cfg, demand_state)
    p = add_features(p, cfg)
    return p, demand_state
