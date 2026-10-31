"""Expected-demand estimation.

Two models, both fitted only on the training split and never on labels:
  * statistical: category weekday / month / promotion / holiday factors x a deseasonalised rolling
    base rate computed over "healthy" days;
  * lightgbm: Poisson regression on lagged sales, calendar, promotion and store/product attributes.
The model with lower Poisson deviance on validation days is used (config demand.model=auto).

Frozen baseline: during a zero-sale streak, history features are taken from the first day of the
streak. A phantom stock-out therefore cannot pull its own expected demand down to zero.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from .utils import get_logger, group_cumsum, group_start_index, group_starts, rolling_mean

log = get_logger()

LGBM_FEATURES = [
    "f_r7",
    "f_r28",
    "f_base",
    "f_last_sale_gap",
    "dow",
    "month",
    "doy",
    "holiday_flag",
    "pre_holiday_flag",
    "promo_flag",
    "discount_pct",
    "cat_code",
    "store_code",
    "unit_price_f",
]


# ---------------------------------------------------------------------------
# History / streak structure (uses only sales and recorded stock)
# ---------------------------------------------------------------------------


def add_history(panel: pd.DataFrame, cfg: dict) -> pd.DataFrame:
    p = panel
    sid = p["series_id"].to_numpy()
    starts = group_starts(sid)
    units = p["units_sold"].to_numpy(dtype=float)
    observed = p["sales_observed"].to_numpy()
    opening = p["opening_stock"].to_numpy(dtype=float)
    window = int(cfg["demand"]["base_window_days"])

    # preliminary rate for store-closure detection
    prelim_ok = observed & (opening > 0)
    prelim = rolling_mean(np.where(prelim_ok, units, np.nan), starts, window, min_periods=7)
    fast = prelim >= float(cfg["demand"]["fast_mover_rate"])
    cand = fast & observed & p["inventory_valid"].to_numpy() & (opening > 0)
    tmp = pd.DataFrame(
        {"store_id": p["store_id"].to_numpy(), "date": p["date"].to_numpy(), "cand": cand, "zero": cand & (units == 0)}
    )
    agg = tmp.groupby(["store_id", "date"], observed=True).agg(n_fast=("cand", "sum"), n_zero=("zero", "sum"))
    agg["store_zero_share"] = np.where(agg["n_fast"] > 0, agg["n_zero"] / agg["n_fast"].clip(lower=1), np.nan)
    agg["closure_flag"] = (agg["n_fast"] >= int(cfg["closure"]["min_fast_skus"])) & (
        agg["store_zero_share"] >= float(cfg["closure"]["zero_share_threshold"])
    )
    agg = agg.reset_index()[["store_id", "date", "store_zero_share", "closure_flag"]]
    p = p.drop(columns=[c for c in ("store_zero_share", "closure_flag") if c in p.columns])
    p = p.merge(agg, on=["store_id", "date"], how="left", sort=False)
    p["closure_flag"] = p["closure_flag"].fillna(False).astype(bool)
    closure = p["closure_flag"].to_numpy()

    zero = observed & (units == 0) & ~closure
    positive = observed & (units > 0)
    reset_ids = np.cumsum(starts | positive)
    streak = group_cumsum(zero.astype(float), reset_ids)
    gstart = group_start_index(starts | positive)
    streak_start_row = np.where(positive[gstart], gstart + 1, gstart)
    idx = np.arange(len(p))
    anchor = np.where(streak > 0, np.minimum(streak_start_row, idx), idx)

    p["zero_sale"] = zero
    p["zero_streak"] = streak.astype(np.int32)
    p["_reset_id"] = reset_ids
    p["_anchor"] = anchor
    p["streak_start_date"] = p["date"].to_numpy()[anchor]
    p["healthy"] = observed & (opening > 0) & ~closure & (streak < 7) & p["inventory_valid"].to_numpy()

    st_idx = group_start_index(starts)
    for flag, col in (
        (positive, "days_since_last_sale"),
        (p["inferred_receipt_flag"].to_numpy(), "days_since_receipt"),
    ):
        last = np.maximum.accumulate(np.where(flag, idx, -1))
        p[col] = np.where(last >= st_idx, idx - last, np.nan)
    # strictly before today, so it can be used as a demand-model input without leaking today's sales
    last_incl = np.maximum.accumulate(np.where(positive, idx, -1))
    last_prev = np.r_[-1, last_incl[:-1]]
    p["days_since_prev_sale"] = np.where(last_prev >= st_idx, idx - last_prev, np.nan)
    return p


# ---------------------------------------------------------------------------
# Statistical model
# ---------------------------------------------------------------------------


def _fit_factors(p: pd.DataFrame, train_mask: np.ndarray) -> dict:
    h = p.loc[
        train_mask & p["healthy"].to_numpy(),
        [
            "series_id",
            "category",
            "units_sold",
            "dow",
            "month",
            "promo_flag",
            "discount_pct",
            "holiday_flag",
            "pre_holiday_flag",
        ],
    ].copy()
    h["category"] = h["category"].astype(str)
    smean = h.groupby("series_id")["units_sold"].transform("mean")
    h = h[smean > 0]
    h["ratio"] = h["units_sold"] / smean[smean > 0]
    plain = ~h["promo_flag"] & ~h["holiday_flag"] & ~h["pre_holiday_flag"]

    def _shrunk(group_cols, frame, value="ratio", k=200):
        g = frame.groupby(group_cols)[value].agg(["mean", "count"])
        return ((g["mean"] * g["count"] + 1.0 * k) / (g["count"] + k)).to_dict()

    dow_f = _shrunk(["category", "dow"], h[plain])
    h["r1"] = h["ratio"] / [dow_f.get((c, d), 1.0) for c, d in zip(h["category"], h["dow"], strict=False)]
    month_f = _shrunk(["category", "month"], h[plain], "r1")
    h["r2"] = h["r1"] / [month_f.get((c, m), 1.0) for c, m in zip(h["category"], h["month"], strict=False)]
    promo_slope = {}
    for c, g in h[h["promo_flag"] & (h["discount_pct"] > 0)].groupby("category"):
        promo_slope[c] = float(np.clip(((g["r2"] - 1) / g["discount_pct"]).mean(), 0, 10)) if len(g) >= 30 else 2.0
    # Phase D (careful): category × day-of-week lift on promo days. Makes a promo Friday with
    # zero sales more surprising than a flat promo multiplier. Fit on healthy train rows only.
    promo_rows = h[h["promo_flag"]]
    promo_dow = _shrunk(["category", "dow"], promo_rows, "r2", k=80) if len(promo_rows) >= 50 else {}
    hol_f = _shrunk("category", h[h["holiday_flag"] & ~h["promo_flag"]], "r2", k=50)
    pre_f = _shrunk("category", h[h["pre_holiday_flag"] & ~h["promo_flag"]], "r2", k=50)
    return {
        "dow": dow_f,
        "month": month_f,
        "promo_slope": promo_slope,
        "promo_dow": promo_dow,
        "holiday": hol_f,
        "pre_holiday": pre_f,
    }


def season_factor(p: pd.DataFrame, f: dict) -> np.ndarray:
    cat = p["category"].astype(str).to_numpy()
    dow = p["dow"].to_numpy()
    month = p["month"].to_numpy()
    out = np.ones(len(p))

    # vectorised lookups through small frames
    def lookup(table, keys):
        if not table:
            return np.ones(len(p))
        s = pd.Series(table)
        idx = pd.MultiIndex.from_arrays(keys) if len(keys) > 1 else pd.Index(keys[0])
        return s.reindex(idx).fillna(1.0).to_numpy()

    out *= lookup(f["dow"], [cat, dow])
    out *= lookup(f["month"], [cat, month])
    slope = pd.Series(f["promo_slope"]).reindex(cat).fillna(2.0).to_numpy() if f.get("promo_slope") else 2.0
    promo = p["promo_flag"].to_numpy()
    promo_mult = 1.0 + slope * p["discount_pct"].to_numpy()
    # Mild DoW×promo interaction (defaults to 1.0 when table empty / old pickled state).
    promo_dow = lookup(f.get("promo_dow") or {}, [cat, dow])
    # Blend toward 1.0 so sparse cells cannot explode expected demand.
    promo_dow = 0.5 + 0.5 * np.clip(promo_dow, 0.5, 2.0)
    out *= np.where(promo, promo_mult * promo_dow, 1.0)
    out *= np.where(p["holiday_flag"].to_numpy(), lookup(f["holiday"], [cat]), 1.0)
    out *= np.where(p["pre_holiday_flag"].to_numpy(), lookup(f["pre_holiday"], [cat]), 1.0)
    return np.clip(out, 0.05, 20.0)


def _base_rates(p: pd.DataFrame, season: np.ndarray, cfg: dict):
    starts = group_starts(p["series_id"].to_numpy())
    units = p["units_sold"].to_numpy(dtype=float)
    healthy = p["healthy"].to_numpy()
    y_ds = np.where(healthy, units / season, np.nan)
    window = int(cfg["demand"]["base_window_days"])
    minp = int(cfg["demand"]["min_history_days"])
    base = rolling_mean(y_ds, starts, window, min_periods=minp)
    longer = rolling_mean(y_ds, starts, 365, min_periods=minp)
    base = np.where(np.isnan(base), longer, base)
    raw = np.where(healthy, units, np.nan)
    r7 = rolling_mean(raw, starts, 7, min_periods=3)
    r28 = rolling_mean(raw, starts, 28, min_periods=7)
    b28 = rolling_mean(y_ds, starts, 28, min_periods=7)
    return base, r7, r28, b28


# ---------------------------------------------------------------------------
# LightGBM model
# ---------------------------------------------------------------------------


def _lgbm_frame(p: pd.DataFrame, anchor: np.ndarray, base, r7, r28, state: dict) -> pd.DataFrame:
    gap = p["days_since_prev_sale"].to_numpy(dtype=float)
    X = pd.DataFrame(
        {
            "f_r7": r7[anchor],
            "f_r28": r28[anchor],
            "f_base": base[anchor],
            "f_last_sale_gap": np.minimum(gap[anchor], 60),
            "dow": p["dow"].to_numpy(),
            "month": p["month"].to_numpy(),
            "doy": p["doy"].to_numpy(),
            "holiday_flag": p["holiday_flag"].to_numpy().astype(np.int8),
            "pre_holiday_flag": p["pre_holiday_flag"].to_numpy().astype(np.int8),
            "promo_flag": p["promo_flag"].to_numpy().astype(np.int8),
            "discount_pct": p["discount_pct"].to_numpy(),
            "cat_code": pd.Categorical(p["category"].astype(str), categories=state["categories"]).codes,
            "store_code": pd.Categorical(p["store_id"].astype(str), categories=state["stores"]).codes,
            "unit_price_f": p["unit_price"].to_numpy(dtype=float),
        }
    )
    return X


def _poisson_deviance(y, mu):
    mu = np.maximum(mu, 1e-6)
    with np.errstate(divide="ignore", invalid="ignore"):
        term = np.where(y > 0, y * np.log(y / mu), 0.0)
    return float(2 * np.mean(term - (y - mu)))


def _estimate_dispersion(y, mu, band):
    out = {}
    for b in np.unique(band):
        m = band == b
        num = np.sum(mu[m] ** 2)
        den = np.sum((y[m] - mu[m]) ** 2 - mu[m])
        out[str(b)] = float(np.clip(num / den, 0.5, 50.0)) if den > 0 else 50.0
    return out


def velocity_band(rate: np.ndarray, cfg: dict) -> np.ndarray:
    slow = float(cfg["demand"]["slow_mover_rate"])
    fast = float(cfg["demand"]["fast_mover_rate"])
    return np.where(rate >= fast, "fast", np.where(rate >= slow, "medium", "slow"))


def fit_demand(p: pd.DataFrame, cfg: dict) -> dict:
    """Fit both demand models on the training split. p must already have add_history() columns."""
    train_end = pd.Timestamp(cfg["splits"]["train_end"])
    val_end = pd.Timestamp(cfg["splits"]["val_end"])
    warm = p["date"].min() + pd.Timedelta(days=int(cfg["splits"]["warmup_days"]))
    dates = p["date"].to_numpy()
    train_mask = dates <= np.datetime64(train_end)
    state = {
        "factors": _fit_factors(p, train_mask),
        "categories": sorted(p["category"].astype(str).unique()),
        "stores": sorted(p["store_id"].astype(str).unique()),
    }
    season = season_factor(p, state["factors"])
    base, r7, r28, _ = _base_rates(p, season, cfg)
    anchor = p["_anchor"].to_numpy()
    expected_stat = np.nan_to_num(base[anchor]) * season

    healthy = p["healthy"].to_numpy()
    fit_rows = train_mask & healthy & (dates >= np.datetime64(warm)) & ~np.isnan(base[anchor])
    val_rows = (
        (dates > np.datetime64(train_end)) & (dates <= np.datetime64(val_end)) & healthy & ~np.isnan(base[anchor])
    )
    y = p["units_sold"].to_numpy(dtype=float)

    comparison = {
        "statistical": {
            "val_poisson_deviance": _poisson_deviance(y[val_rows], expected_stat[val_rows]),
            "val_mae": float(np.mean(np.abs(y[val_rows] - expected_stat[val_rows]))),
        }
    }
    choice = "statistical"
    want = cfg["demand"].get("model", "auto")
    if want in ("auto", "lightgbm"):
        try:
            import lightgbm as lgb

            X = _lgbm_frame(p, anchor, base, r7, r28, state)
            idx = np.flatnonzero(fit_rows)
            cap = int(cfg["demand"]["lgbm_max_train_rows"])
            if len(idx) > cap:
                idx = np.sort(np.random.default_rng(0).choice(idx, cap, replace=False))
            model = lgb.LGBMRegressor(
                objective="poisson",
                n_estimators=400,
                learning_rate=0.05,
                num_leaves=63,
                min_child_samples=50,
                subsample=0.8,
                subsample_freq=1,
                colsample_bytree=0.9,
                verbose=-1,
                random_state=0,
                deterministic=True,
                force_col_wise=True,
            )
            model.fit(X.iloc[idx], y[idx], categorical_feature=["cat_code", "store_code"])
            mu_l = model.predict(X[val_rows])
            comparison["lightgbm"] = {
                "val_poisson_deviance": _poisson_deviance(y[val_rows], mu_l),
                "val_mae": float(np.mean(np.abs(y[val_rows] - mu_l))),
            }
            state["lgbm"] = model
            if (
                want == "lightgbm"
                or comparison["lightgbm"]["val_poisson_deviance"] < comparison["statistical"]["val_poisson_deviance"]
            ):
                choice = "lightgbm"
        except Exception as exc:  # pragma: no cover - environment dependent
            log.warning("LightGBM demand model unavailable (%s); using statistical baseline", exc)
            comparison["lightgbm"] = {"error": str(exc)}
    state["choice"] = choice
    state["comparison"] = comparison
    mu_train = (
        expected_stat
        if choice == "statistical"
        else state["lgbm"].predict(_lgbm_frame(p, anchor, base, r7, r28, state))
    )
    band = velocity_band(np.nan_to_num(base[anchor]), cfg)
    state["dispersion"] = _estimate_dispersion(y[fit_rows], np.maximum(mu_train[fit_rows], 1e-6), band[fit_rows])
    log.info(
        "Demand models (validation Poisson deviance): %s -> using %s",
        {k: round(v.get("val_poisson_deviance", np.nan), 4) for k, v in comparison.items()},
        choice,
    )
    log.info("Negative Binomial dispersion r by velocity band: %s", state["dispersion"])
    return state


def apply_demand(p: pd.DataFrame, cfg: dict, state: dict) -> pd.DataFrame:
    season = season_factor(p, state["factors"])
    base, r7, r28, b28 = _base_rates(p, season, cfg)
    anchor = p["_anchor"].to_numpy()
    expected_stat = np.nan_to_num(base[anchor]) * season
    if state["choice"] == "lightgbm":
        expected = state["lgbm"].predict(_lgbm_frame(p, anchor, base, r7, r28, state))
    else:
        expected = expected_stat
    closure = p["closure_flag"].to_numpy()
    expected = np.where(closure, 0.0, np.maximum(expected, 0.0))
    p["season_factor"] = season
    p["base_rate_live"] = base
    p["base_rate"] = base[anchor]
    p["base_rate_28"] = b28
    p["low_history"] = np.isnan(p["base_rate"].to_numpy())
    p["expected_stat"] = np.where(closure, 0.0, expected_stat)
    p["expected_units"] = expected
    p["velocity_band"] = velocity_band(np.nan_to_num(p["base_rate"].to_numpy()), cfg)

    r = pd.Series(state["dispersion"]).reindex(p["velocity_band"]).fillna(5.0).to_numpy()
    mu = np.maximum(expected, float(cfg["demand"]["min_expected"]))
    zero = p["zero_sale"].to_numpy()
    log10_p0 = r * np.log10(r / (r + mu))  # log10 P(zero sales | NB(mu, r))
    reset_ids = p["_reset_id"].to_numpy()
    p["p_zero_today"] = 10**log10_p0
    p["surprise"] = group_cumsum(np.where(zero, -log10_p0, 0.0), reset_ids)
    p["expected_units_in_streak"] = group_cumsum(np.where(zero, expected, 0.0), reset_ids)
    return p
