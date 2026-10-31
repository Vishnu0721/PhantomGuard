"""Possible-cause hints for alerts. These are heuristics from the data patterns, NOT confirmed causes;
the store team confirms the actual cause during the physical inspection."""

from __future__ import annotations

import numpy as np
import pandas as pd

CAUSES = {
    "receiving_error": "Possible receiving / delivery error - stock recorded on arrival may never have reached the shelf",
    "theft_or_damage": "Possible theft, damage or unrecorded removal - a normally steady seller stopped abruptly",
    "chain_wide": "Possible chain-wide supply or delisting issue - other stores are also not selling it",
    "slow_mover_noise": "Possibly normal slow-mover silence - verify before acting",
    "store_disruption": "Possible store-wide disruption (closure, POS or data outage)",
    "unclear": "Cause unclear from data - check shelf, backroom and planogram",
}


CAUSE_LABELS = {
    "receiving_error": "Delivery / receiving error",
    "theft_or_damage": "Theft or damage",
    "chain_wide": "Chain-wide supply issue",
    "slow_mover_noise": "Slow seller - verify",
    "store_disruption": "Store-wide disruption",
    "unclear": "Unclear - full check",
}


def possible_cause(r: pd.Series) -> str:
    zs = r.get("store_zero_share", np.nan)
    if pd.notna(zs) and zs >= 0.5:
        return "store_disruption"
    peer = r.get("peer_ratio_7", np.nan)
    if (pd.notna(peer) and peer < 0.4) or r.get("trend_ratio", 1.0) < 0.6:
        return "chain_wide"
    if bool(r.get("receipt_before_streak", False)):
        return "receiving_error"
    if r.get("velocity_band") == "slow" and r.get("surprise", 0) < 1.5:
        return "slow_mover_noise"
    if r.get("velocity_band") in ("fast", "medium") and r.get("surprise", 0) >= 2:
        return "theft_or_damage"
    return "unclear"


def add_possible_cause(alerts: pd.DataFrame) -> pd.DataFrame:
    codes = [possible_cause(r) for _, r in alerts.iterrows()] if len(alerts) else []
    alerts["possible_cause_code"] = codes
    alerts["possible_cause"] = [CAUSES[c] for c in codes]
    alerts["possible_cause_label"] = [CAUSE_LABELS[c] for c in codes]
    return alerts


def synthetic_cause_agreement(alerts: pd.DataFrame, events: pd.DataFrame) -> dict:
    """SYNTHETIC-ONLY sanity check: compare hints with the simulator's recorded root cause."""
    if events is None or alerts.empty or "root_cause" not in events.columns:
        return {}
    ep = events[events["cause"] == "phantom_episode"].copy()
    ep["start_date"] = pd.to_datetime(ep["start_date"])
    ep["end_date"] = pd.to_datetime(ep["end_date"])
    a = alerts[["date", "store_id", "sku_id", "possible_cause_code"]].copy()
    m = a.merge(ep[["store_id", "sku_id", "start_date", "end_date", "root_cause"]], on=["store_id", "sku_id"])
    m = m[(m["date"] >= m["start_date"]) & (m["date"] <= m["end_date"])]
    if m.empty:
        return {}
    tab = pd.crosstab(m["root_cause"], m["possible_cause_code"])
    rec = m[m["root_cause"] == "receiving_error"]
    thf = m[m["root_cause"].isin(["theft_or_damage", "partial_shrinkage"])]
    return {
        "alerts_matched_to_true_phantoms": int(len(m)),
        "receiving_error_hint_rate_on_true_receiving_errors": float(
            (rec["possible_cause_code"] == "receiving_error").mean()
        )
        if len(rec)
        else None,
        "receiving_error_hint_rate_on_true_shrinkage": float((thf["possible_cause_code"] == "receiving_error").mean())
        if len(thf)
        else None,
        "crosstab": tab.to_dict(),
    }
