"""Plain-language reason codes for each alert, computed from the same transparent features."""

from __future__ import annotations

import numpy as np
import pandas as pd

from .anomaly_detection import model_feature_names

FEATURE_LABELS = {
    "zero_streak": "days without a sale",
    "log_surprise": "how unlikely the zero run is (log)",
    "surprise": "how unlikely the zero run is",
    "expected_units_in_streak": "units expected during the streak",
    "base_rate": "normal daily sales",
    "p_zero_today": "chance of a zero day",
    "on_hand": "recorded stock",
    "days_of_cover": "days of cover",
    "stock_unchanged_days": "days recorded stock has not moved",
    "days_since_receipt": "days since last delivery",
    "promo_days_in_streak": "promotion days with no sales",
    "holiday_in_streak": "holiday days with no sales",
    "peer_ratio_7": "sales at other stores",
    "store_zero_share": "store-wide zero sales",
    "trend_ratio": "recent demand trend",
    "receipt_before_streak": "delivery just before sales stopped",
    "discount_pct": "discount",
    "dow": "day of week",
    "velocity_code": "sales speed band",
    "anomaly_ratio": "silence length × normal demand",
    "promo_pressure": "promo days × demand during silence",
    "missed_units_per_day": "expected units missed per silent day",
}


def _fmt(x, nd=1):
    return "n/a" if x is None or (isinstance(x, float) and np.isnan(x)) else f"{x:.{nd}f}"


def chance_text(surprise: float) -> str:
    """Plain-English odds for P(zero run) = 10**-surprise, e.g. 'about 1 in 270,000'."""
    if not np.isfinite(surprise) or surprise >= 9:
        return "less than 1 in 1 billion"
    p = 10 ** (-surprise)
    if p >= 0.01:
        return f"about {p:.0%}" if p >= 0.1 else f"about {p:.1%}"
    odds = 1 / p
    digits = int(np.floor(np.log10(odds))) - 1  # keep two significant figures
    return f"about 1 in {int(round(odds, -digits)):,}"


def reasons_for_row(r: pd.Series) -> tuple[list[str], list[str]]:
    """Return (supporting reasons, caveats)."""
    why, caveats = [], []
    streak = int(r["zero_streak"])
    why.append(
        f"ZERO_STREAK: no sales for {streak} day{'s' if streak != 1 else ''} while the system shows "
        f"{int(r['on_hand'])} units in stock"
    )
    exp_units = float(r["expected_units_in_streak"])
    if exp_units >= 1:
        chance = chance_text(float(r["surprise"]))
        units = f"{exp_units:,.0f}" if exp_units >= 20 else f"{exp_units:.1f}"
        why.append(
            f"UNUSUAL_SILENCE: about {units} units would normally sell in this period; "
            f"chance of selling none is {chance}"
        )
    peer = r.get("peer_ratio_7", np.nan)
    if pd.notna(peer):
        if peer >= 0.7:
            why.append(f"PEERS_SELLING: the same SKU sold at {peer:.0%} of its expected rate in other stores this week")
        elif peer < 0.4:
            caveats.append(
                f"PEERS_ALSO_LOW: other stores also sold only {peer:.0%} of expected - possible "
                f"chain-wide supply, delisting or demand issue"
            )
    if r.get("stock_unchanged_days", 0) >= 3:
        why.append(f"STOCK_FROZEN: recorded stock unchanged for {int(r['stock_unchanged_days'])} days")
    if bool(r.get("receipt_before_streak", False)):
        why.append(
            "DELIVERY_THEN_SILENCE: a delivery was recorded in the week before sales stopped "
            "(stock may not have reached the shelf)"
        )
    if r.get("promo_days_in_streak", 0) > 0:
        why.append(f"PROMO_NO_SALES: {int(r['promo_days_in_streak'])} promotion day(s) with zero sales")
    if r.get("holiday_in_streak", 0) > 0:
        why.append("HOLIDAY_NO_SALES: zero sales through a normally busy holiday period")
    if r.get("velocity_band") == "slow":
        caveats.append(f"SLOW_MOVER: normally sells only {_fmt(r['base_rate'], 2)} units/day, so gaps are common")
    if r.get("trend_ratio", 1.0) < 0.6:
        caveats.append("DECLINING_DEMAND: sales were already falling before the streak (possible delisting / fade)")
    zs = r.get("store_zero_share", np.nan)
    if pd.notna(zs) and zs >= 0.4:
        caveats.append(f"STORE_WIDE_ZEROS: {zs:.0%} of fast-moving items in this store also had no sales")
    return why, caveats


def add_reason_codes(alerts: pd.DataFrame) -> pd.DataFrame:
    if alerts.empty:
        alerts["reasons"] = []
        alerts["caveats"] = []
        alerts["reason_codes"] = []
        return alerts
    out = [reasons_for_row(r) for _, r in alerts.iterrows()]
    alerts["reasons"] = [" | ".join(w) for w, _ in out]
    alerts["caveats"] = [" | ".join(c) for _, c in out]
    alerts["reason_codes"] = [",".join(x.split(":")[0] for x in w + c) for w, c in out]
    if "list_tier" in alerts.columns:
        pad = alerts["list_tier"].astype(str).eq("closure_pad")
        if pad.any():
            alerts.loc[pad, "reasons"] = (
                "STORE_CLOSED_PAD: store-wide silence that day; slot filled only for the 20-check budget"
            )
            alerts.loc[pad, "caveats"] = "NOT_A_LOCAL_SHELF_SIGNAL"
            alerts.loc[pad, "reason_codes"] = "STORE_CLOSED_PAD"
    return alerts


def model_drivers(model, X: pd.DataFrame, top: int = 3) -> list[str]:
    """Top feature contributions from LightGBM (SHAP-style pred_contrib). Empty if unsupported."""
    if model is None:
        return [""] * len(X)
    if getattr(model, "_phantomguard_kind", "") == "pre70_booster" or type(model).__name__ == "Pre70BoosterModel":
        return [""] * len(X)
    feats = model_feature_names(model)
    missing = [c for c in feats if c not in X.columns]
    if missing:
        return [""] * len(X)
    mat = X[feats].astype(float)
    try:
        contrib = model.predict(mat, pred_contrib=True)
    except Exception:
        try:
            contrib = model.booster_.predict(mat, pred_contrib=True)
        except Exception:
            return [""] * len(X)
    contrib = np.asarray(contrib)[:, : len(feats)]
    out = []
    for row in contrib:
        order = np.argsort(-np.abs(row))[:top]
        out.append(
            "; ".join(
                f"{FEATURE_LABELS.get(feats[i], feats[i])} ({'+' if row[i] > 0 else '-'}{abs(row[i]):.2f})"
                for i in order
            )
        )
    return out
