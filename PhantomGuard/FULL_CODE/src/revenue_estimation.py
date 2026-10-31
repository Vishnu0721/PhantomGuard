"""Revenue-at-risk estimates. These are ESTIMATES built from expected demand and configurable
assumptions (config section `revenue`), not measured or recovered revenue.

* value_missed_to_date  = expected units during the zero-sale streak x unit price
* recoverable_next_h    = expected daily units x horizon days x unit price x recovery_rate
* inspection_cost       = inspection minutes / 60 x staff cost per hour
Incidents are de-duplicated by (store, sku, streak start) so a multi-day alert is counted once.
"""

from __future__ import annotations

import numpy as np
import pandas as pd


def add_revenue_columns(alerts: pd.DataFrame, cfg: dict) -> pd.DataFrame:
    rc = cfg["revenue"]
    price = alerts["unit_price"].astype(float).fillna(0.0)
    daily = alerts["expected_units"].astype(float).clip(lower=0)
    base = alerts["base_rate"].astype(float).fillna(0.0)
    daily = np.maximum(daily, base)
    alerts["value_missed_to_date"] = (alerts["expected_units_in_streak"].astype(float) * price).round(2)
    alerts["recoverable_next_h"] = (daily * rc["forward_horizon_days"] * price * rc["recovery_rate"]).round(2)
    alerts["inspection_cost"] = round(rc["inspection_minutes"] / 60.0 * rc["staff_cost_per_hour"], 2)
    alerts["net_value_if_confirmed"] = (alerts["recoverable_next_h"] - alerts["inspection_cost"]).round(2)
    return alerts


def dedupe_incidents(alerts: pd.DataFrame) -> pd.DataFrame:
    if alerts.empty:
        return alerts
    a = alerts.sort_values("date")
    return a.groupby(["store_id", "sku_id", "streak_start_date"], as_index=False).tail(1)


def summarize(alerts: pd.DataFrame, cfg: dict) -> dict:
    rc = cfg["revenue"]
    inc = dedupe_incidents(alerts)
    n_alerts = len(alerts)
    return {
        "currency": rc["currency"],
        "alerts": int(n_alerts),
        "unique_incidents": int(len(inc)),
        "estimated_value_missed_to_date": float(inc["value_missed_to_date"].sum()) if len(inc) else 0.0,
        "estimated_recoverable_next_horizon": float(inc["recoverable_next_h"].sum()) if len(inc) else 0.0,
        "inspection_cost_total": float(n_alerts * rc["inspection_minutes"] / 60.0 * rc["staff_cost_per_hour"]),
        "inspection_hours": float(n_alerts * rc["inspection_minutes"] / 60.0),
        "assumptions": {
            k: rc[k] for k in ("forward_horizon_days", "recovery_rate", "inspection_minutes", "staff_cost_per_hour")
        },
        "note": (
            "Estimates from expected demand and stated assumptions applied to ALL alerts "
            "(not confirmed hits). Recovery rate and horizon are invented operational assumptions; "
            "at ~0.40 baseline precision many alerts are misses. Not measured or recovered revenue."
        ),
    }


def summarize_verified_impact(audits: pd.DataFrame, alerts: pd.DataFrame) -> dict:
    """₹ impact from Physical Inspection counts only — never from planning assumptions.

    Requires a saved shelf count and/or corrected stock count. Missing counts are skipped
    (never treated as zero). Confirmed-phantom outcomes without a count do not invent a gap.
    """
    from .audit_service import CONFIRMED, confirmed_gap_rupees

    empty = {
        "available": False,
        "reason": "No inspection audits with a saved shelf or corrected count yet.",
        "n_audits": 0,
        "n_with_count": 0,
        "n_confirmed_outcome": 0,
        "confirmed_gap_total": 0.0,
        "follow_up_needed": 0,
        "rows": [],
        "note": (
            "Verified impact uses only Physical Inspection counts × unit price. "
            "It is not annualised and is not mixed into the planning estimate."
        ),
    }
    if audits is None or len(audits) == 0:
        return empty
    a = audits.copy()
    if "store_id" not in a.columns or "sku_id" not in a.columns:
        return empty
    a["store_id"] = a["store_id"].astype(str)
    a["sku_id"] = a["sku_id"].astype(str)
    need = {"store_id", "sku_id", "on_hand", "unit_price"}
    if alerts is None or len(alerts) == 0 or not need.issubset(set(alerts.columns)):
        return {**empty, "reason": "Alerts lack on_hand/unit_price needed to price counted gaps."}
    price_map = (
        alerts[["store_id", "sku_id", "on_hand", "unit_price", "product_name"]]
        if "product_name" in alerts.columns
        else alerts[["store_id", "sku_id", "on_hand", "unit_price"]].assign(product_name="")
    )
    price_map = price_map.copy()
    price_map["store_id"] = price_map["store_id"].astype(str)
    price_map["sku_id"] = price_map["sku_id"].astype(str)
    # One price/stock row per store-SKU (latest alert row is fine for pricing).
    price_map = price_map.drop_duplicates(["store_id", "sku_id"], keep="last")
    m = a.merge(price_map, on=["store_id", "sku_id"], how="left")
    rows = []
    for r in m.itertuples(index=False):
        gap = confirmed_gap_rupees(
            getattr(r, "on_hand", None),
            getattr(r, "unit_price", None),
            getattr(r, "units_found", None),
            getattr(r, "corrected_on_hand", None),
        )
        if gap is None:
            continue
        rows.append(
            {
                "alert_date": getattr(r, "alert_date", ""),
                "store_id": r.store_id,
                "sku_id": r.sku_id,
                "product_name": getattr(r, "product_name", ""),
                "outcome": getattr(r, "outcome", ""),
                "action_taken": getattr(r, "action_taken", None),
                "follow_up_needed": int(getattr(r, "follow_up_needed", 0) or 0),
                "confirmed_gap": float(gap),
            }
        )
    if not rows:
        return {
            **empty,
            "available": False,
            "n_audits": int(len(a)),
            "n_confirmed_outcome": int(a["outcome"].isin(CONFIRMED).sum()) if "outcome" in a.columns else 0,
            "follow_up_needed": int(pd.to_numeric(a.get("follow_up_needed"), errors="coerce").fillna(0).sum())
            if "follow_up_needed" in a.columns
            else 0,
            "reason": "Inspections exist, but none have a shelf/corrected count to price a gap.",
        }
    frame = pd.DataFrame(rows)
    return {
        "available": True,
        "n_audits": int(len(a)),
        "n_with_count": int(len(frame)),
        "n_confirmed_outcome": int(a["outcome"].isin(CONFIRMED).sum()) if "outcome" in a.columns else 0,
        "confirmed_gap_total": float(frame["confirmed_gap"].sum()),
        "follow_up_needed": int(frame["follow_up_needed"].sum()),
        "rows": rows,
        "note": empty["note"],
    }
