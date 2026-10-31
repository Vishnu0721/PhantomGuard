"""Transparent anomaly features for every SKU-store-day. Uses sales, recorded stock, promotions,
calendar and master data only; never labels."""

from __future__ import annotations

import numpy as np
import pandas as pd

from .demand_forecasting import add_history, apply_demand
from .utils import get_logger, group_cumsum, group_starts, rolling_mean, rolling_sum

log = get_logger()

# Leakage-safe only: derived from sales/stock/promo/calendar/master — never labels.
# Phase 5 adds continuous ranking cues (adaptive silence × demand, promo pressure) so the
# supervised model can learn early/high-value phantoms without a hard listwise rewrite.
# E1 (industry plan): past-only rolling sales / expected windows + peer_ratio_14.
MODEL_FEATURES = [
    "zero_streak",
    "log_surprise",
    "surprise",
    "expected_units_in_streak",
    "base_rate",
    "p_zero_today",
    "on_hand",
    "days_of_cover",
    "stock_unchanged_days",
    "days_since_receipt",
    "promo_days_in_streak",
    "holiday_in_streak",
    "peer_ratio_7",
    "store_zero_share",
    "trend_ratio",
    "receipt_before_streak",
    "discount_pct",
    "dow",
    "velocity_code",
    # Phase 5 ranking features (injection labels unused here)
    "anomaly_ratio",
    "promo_pressure",
    "missed_units_per_day",
    # E1 rolling pack (exclude current day — no same-day leakage)
    "sales_avg_7",
    "sales_avg_14",
    "sales_avg_28",
    "sales_vs_exp_7",
    "sales_vs_exp_14",
    "sales_vs_exp_28",
    "peer_ratio_14",
    # Phase-3 feature packs (shortlist-protection plan) — past-only
    "inventory_vs_expected",
    "stock_move_7",
    "stock_persistence_ratio",
    "same_dow_sales_avg",
    "demand_cv_28",
    "sales_decline_7_28",
    "peer_selling_share",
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

    # E1 — peer_ratio_14 (same leave-one-out construction, longer window)
    u14 = rolling_sum(units, starts, 14)
    e14 = rolling_sum(expected, starts, 14)
    tmp14 = pd.DataFrame({"sku_id": p["sku_id"].to_numpy(), "date": p["date"].to_numpy(), "u14": u14, "e14": e14})
    tot14 = tmp14.groupby(["sku_id", "date"], observed=True)[["u14", "e14"]].transform("sum")
    cnt14 = tmp14.groupby(["sku_id", "date"], observed=True)["u14"].transform("size").to_numpy()
    peer_u14 = tot14["u14"].to_numpy() - u14
    peer_e14 = tot14["e14"].to_numpy() - e14
    with np.errstate(divide="ignore", invalid="ignore"):
        peer14 = np.where((cnt14 > 1) & (peer_e14 >= 0.5), peer_u14 / peer_e14, np.nan)
    p["peer_ratio_14"] = np.clip(peer14, 0, 5)

    # E1 — past-only rolling sales (NaN on unobserved sales days) vs expected
    obs = np.where(p["sales_observed"].to_numpy(), p["units_sold"].to_numpy(dtype=float), np.nan)
    for w in (7, 14, 28):
        s_avg = rolling_mean(obs, starts, w, min_periods=max(3, w // 4), exclude_current=True)
        e_avg = rolling_mean(expected.astype(float), starts, w, min_periods=max(3, w // 4), exclude_current=True)
        p[f"sales_avg_{w}"] = s_avg
        with np.errstate(divide="ignore", invalid="ignore"):
            ratio = np.where(e_avg > 0.05, s_avg / e_avg, np.nan)
        p[f"sales_vs_exp_{w}"] = np.clip(ratio, 0, 5)

    b28 = p["base_rate_28"].to_numpy()
    b56 = p["base_rate_live"].to_numpy()
    with np.errstate(divide="ignore", invalid="ignore"):
        trend = b28[anchor] / b56[anchor]
    p["trend_ratio"] = np.clip(np.where(np.isfinite(trend), trend, 1.0), 0, 5)

    base = np.nan_to_num(p["base_rate"].to_numpy())
    on_hand = p["on_hand"].to_numpy(dtype=float)
    p["days_of_cover"] = np.clip(on_hand / np.maximum(base, 0.01), 0, 365)
    p["promo_days_in_streak"] = group_cumsum(zero & p["promo_flag"].to_numpy(), reset_ids)
    p["holiday_in_streak"] = group_cumsum(
        zero & (p["holiday_flag"].to_numpy() | p["pre_holiday_flag"].to_numpy()), reset_ids
    )
    rec = p["inferred_receipt"].fillna(0).to_numpy()
    # was there a recorded receipt within 7 days before the streak began? (possible receiving error)
    rec7 = rolling_sum((rec > 0).astype(float), starts, 7)
    p["receipt_before_streak"] = np.where(p["zero_streak"].to_numpy() > 0, rec7[np.maximum(anchor - 1, 0)] > 0, False)
    p["log_surprise"] = np.log1p(p["surprise"].to_numpy())
    p["velocity_code"] = pd.Categorical(p["velocity_band"], categories=["slow", "medium", "fast"]).codes
    price = p["unit_price"].to_numpy(dtype=float)
    p["est_value_missed"] = p["expected_units_in_streak"].to_numpy() * np.where(np.isnan(price), 1.0, price)
    p["expected_daily"] = expected

    # Phase 5: continuous ranking cues (no labels). anomaly_ratio ≈ expected missed units over the
    # zero run; short silence on a fast mover scores high even when zero_streak alone looks mild.
    streak = p["zero_streak"].to_numpy(dtype=float)
    p["anomaly_ratio"] = np.clip(streak * np.nan_to_num(base), 0.0, 500.0)
    promo_days = p["promo_days_in_streak"].to_numpy(dtype=float)
    p["promo_pressure"] = np.clip(promo_days * np.log1p(np.nan_to_num(base)), 0.0, 200.0)
    with np.errstate(divide="ignore", invalid="ignore"):
        missed_per = np.where(streak > 0, p["expected_units_in_streak"].to_numpy(dtype=float) / streak, 0.0)
    p["missed_units_per_day"] = np.clip(np.nan_to_num(missed_per), 0.0, 100.0)

    # --- Shortlist-protection plan: inventory / demand / peer packs (past-only) ---
    feat_cfg = cfg.get("features") or {}
    # Inventory pack (their E2)
    with np.errstate(divide="ignore", invalid="ignore"):
        p["inventory_vs_expected"] = np.clip(on_hand / np.maximum(np.nan_to_num(expected), 0.05), 0, 365)
    # Absolute stock change over past 7 days (exclude today): |on_hand_t-1 - on_hand_t-7|
    oh = on_hand.astype(float)
    oh_lag1 = np.roll(oh, 1)
    oh_lag7 = np.roll(oh, 7)
    # invalidate across series boundaries
    sid = p["series_id"].to_numpy()
    oh_lag1 = np.where(sid == np.roll(sid, 1), oh_lag1, np.nan)
    oh_lag7 = np.where(sid == np.roll(sid, 7), oh_lag7, np.nan)
    p["stock_move_7"] = np.abs(oh_lag1 - oh_lag7)
    unchanged = pd.to_numeric(p.get("stock_unchanged_days", 0), errors="coerce").to_numpy(dtype=float)
    p["stock_persistence_ratio"] = np.clip(np.nan_to_num(unchanged) / np.maximum(streak, 1.0), 0, 30)

    # Demand pack (their E3): same-weekday baseline, volatility, decline
    # Same DOW: mean of prior same-dow observed sales within series (expanding, exclude current)
    dow = p["dow"].to_numpy() if "dow" in p.columns else pd.to_datetime(p["date"]).dt.dayofweek.to_numpy()
    same_dow_avg = np.full(len(p), np.nan, dtype=float)
    for d in range(7):
        masked = np.where(dow == d, obs, np.nan)
        avg_d = rolling_mean(masked, starts, 56, min_periods=2, exclude_current=True)
        same_dow_avg = np.where(dow == d, avg_d, same_dow_avg)
    p["same_dow_sales_avg"] = same_dow_avg
    # Coefficient of variation of sales over past 28 (exclude current)
    # approx: std via E[x^2] - E[x]^2
    obs2 = obs**2
    m1 = rolling_mean(obs, starts, 28, min_periods=7, exclude_current=True)
    m2 = rolling_mean(obs2, starts, 28, min_periods=7, exclude_current=True)
    with np.errstate(invalid="ignore", divide="ignore"):
        var = np.maximum(m2 - m1**2, 0.0)
        cv = np.sqrt(var) / np.maximum(m1, 0.05)
    p["demand_cv_28"] = np.clip(cv, 0, 20)
    s7 = p["sales_avg_7"].to_numpy(dtype=float)
    s28 = p["sales_avg_28"].to_numpy(dtype=float)
    with np.errstate(invalid="ignore", divide="ignore"):
        p["sales_decline_7_28"] = np.clip(s7 / np.maximum(s28, 0.05), 0, 5)

    # Peer pack (their E4): fraction of other stores selling this SKU today (leave-one-out)
    sold_flag = (np.nan_to_num(units) > 0).astype(float)
    tmp_s = pd.DataFrame(
        {
            "sku_id": p["sku_id"].to_numpy(),
            "date": p["date"].to_numpy(),
            "sold": sold_flag,
        }
    )
    tot_s = tmp_s.groupby(["sku_id", "date"], observed=True)["sold"].transform("sum")
    cnt_s = tmp_s.groupby(["sku_id", "date"], observed=True)["sold"].transform("size")
    peer_sold = tot_s.to_numpy() - sold_flag
    peer_n = cnt_s.to_numpy() - 1
    with np.errstate(invalid="ignore", divide="ignore"):
        p["peer_selling_share"] = np.clip(np.where(peer_n > 0, peer_sold / peer_n, np.nan), 0, 1)

    # Optional disable packs via config (default: all on for next retrain)
    if feat_cfg.get("inventory_pack") is False:
        for c in ("inventory_vs_expected", "stock_move_7", "stock_persistence_ratio"):
            p[c] = np.nan
    if feat_cfg.get("demand_pack") is False:
        for c in ("same_dow_sales_avg", "demand_cv_28", "sales_decline_7_28"):
            p[c] = np.nan
    if feat_cfg.get("peer_pack") is False:
        p["peer_selling_share"] = np.nan

    warm = p["date"].min() + pd.Timedelta(days=int(cfg["splits"]["warmup_days"]))
    el = cfg["eligibility"]
    eligible = p["inventory_valid"].to_numpy() & (np.nan_to_num(on_hand) >= float(el["min_on_hand"]))
    if el.get("require_sales_observed", True):
        eligible &= p["sales_observed"].to_numpy()
    eligible &= (
        ~p["closure_flag"].to_numpy() & (p["date"].to_numpy() >= np.datetime64(warm)) & ~p["low_history"].to_numpy()
    )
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
