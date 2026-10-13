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
        "assumptions": {k: rc[k] for k in ("forward_horizon_days", "recovery_rate", "inspection_minutes",
                                           "staff_cost_per_hour")},
        "note": "Estimates from expected demand and stated assumptions; not measured or recovered revenue.",
    }
