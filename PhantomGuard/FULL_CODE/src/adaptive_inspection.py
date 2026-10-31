"""Adaptive Inspection Intelligence — Phase 2.

Advisory recommendations only (Inspect now / High priority / Defer / Suppress repeat).
Does **not** remove rows from Top-20 or change submission / scored_panel.

Hard safeguards: never suppress Top-N count-now ranks, confirmed gaps, dual-count
pending, or open CSPI chain cases (when flagged on the row).
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

REC_INSPECT_NOW = "INSPECT_NOW"
REC_HIGH_PRIORITY = "HIGH_PRIORITY"
REC_DEFER = "DEFER"
REC_SUPPRESS_REPEAT = "SUPPRESS_REPEAT"

LABELS = {
    REC_INSPECT_NOW: "Inspect immediately",
    REC_HIGH_PRIORITY: "High-priority inspection",
    REC_DEFER: "Defer (lower urgency)",
    REC_SUPPRESS_REPEAT: "Suppress repeat alert — investigate underlying cause",
}


def _cfg(cfg: dict | None) -> dict:
    innov = (cfg or {}).get("innovations") or {}
    return dict(innov.get("adaptive_inspection") or {})


def adaptive_enabled(cfg: dict | None) -> bool:
    c = _cfg(cfg)
    return bool(c.get("enabled", True)) and bool(c.get("affects_ranking", False) is False)


def _audit_history_for_key(
    audits: pd.DataFrame | None,
    store_id: str,
    sku_id: str,
    *,
    as_of: pd.Timestamp,
    window_days: int,
) -> pd.DataFrame:
    if audits is None or audits.empty:
        return pd.DataFrame()
    a = audits.copy()
    a["store_id"] = a["store_id"].astype(str)
    a["sku_id"] = a["sku_id"].astype(str)
    a = a[(a["store_id"] == str(store_id)) & (a["sku_id"] == str(sku_id))]
    if a.empty:
        return a
    if "alert_date" in a.columns:
        a["_d"] = pd.to_datetime(a["alert_date"], errors="coerce")
    elif "created_at" in a.columns:
        a["_d"] = pd.to_datetime(a["created_at"], errors="coerce")
    else:
        return a
    start = pd.Timestamp(as_of).normalize() - pd.Timedelta(days=int(window_days))
    return a[(a["_d"].notna()) & (a["_d"] >= start) & (a["_d"] <= pd.Timestamp(as_of).normalize())]


def recommend_action(
    row: dict[str, Any] | pd.Series,
    *,
    audits: pd.DataFrame | None = None,
    as_of: pd.Timestamp | str | None = None,
    count_now_ranks: int = 5,
    suppress_min_checks: int = 3,
    suppress_window_days: int = 14,
    high_value_rupees: float = 2000.0,
    open_cspi: bool = False,
    cspi_close_reason: str | None = None,
) -> dict[str, Any]:
    """Return recommendation + reason for one alert row (advisory)."""
    from .cspi_store import (
        CLOSE_INVENTORY_SYNC,
        CLOSE_LOCAL_SHRINK,
        CLOSE_PROMO_MASTER,
    )

    def g(key: str, default=None):
        if isinstance(row, pd.Series):
            return row[key] if key in row.index else default
        return row.get(key, default)

    rank = pd.to_numeric(g("rank"), errors="coerce")
    risk = pd.to_numeric(g("risk_score", g("score")), errors="coerce")
    value = pd.to_numeric(
        g("recoverable_next_h", g("est_value_missed", 0)),
        errors="coerce",
    )
    if value is None or (isinstance(value, float) and not np.isfinite(value)):
        value = 0.0
    lane = str(g("confidence_lane", g("lane", "")) or "").lower()
    recent = str(g("recent_check") or "").strip()
    store_id = str(g("store_id", ""))
    sku_id = str(g("sku_id", ""))
    day = as_of or g("date")
    day = pd.Timestamp(day) if day is not None else pd.Timestamp("today")
    close_reason = (cspi_close_reason or "").strip()

    # --- Hard: never suppress count-now / top ranks ---
    if (pd.notna(rank) and int(rank) <= int(count_now_ranks)) or lane == "count_now":
        return {
            "recommendation": REC_INSPECT_NOW,
            "label": LABELS[REC_INSPECT_NOW],
            "reason": f"Top-{count_now_ranks} / count-now lane — floor safeguard",
            "suppress_allowed": False,
        }

    # Phase 3 — CSPI closed as local shrink: keep pressuring local walks
    if close_reason == CLOSE_LOCAL_SHRINK and not open_cspi:
        return {
            "recommendation": REC_INSPECT_NOW,
            "label": LABELS[REC_INSPECT_NOW],
            "reason": "CSPI closed as local shrink cluster — re-enable store shelf walks",
            "suppress_allowed": False,
        }

    # Phase 3 — CSPI closed as promo / master-data / sync: suppress local repeats (not Top-5)
    if close_reason in (CLOSE_PROMO_MASTER, CLOSE_INVENTORY_SYNC) and not open_cspi:
        return {
            "recommendation": REC_SUPPRESS_REPEAT,
            "label": LABELS[REC_SUPPRESS_REPEAT],
            "reason": (
                f"CSPI closed ({close_reason}) — prefer chain fix over repeating local checks; manager can override"
            ),
            "suppress_allowed": True,
        }

    if open_cspi:
        return {
            "recommendation": REC_DEFER,
            "label": "See chain investigation (defer local)",
            "reason": "Open CSPI case — prefer HQ chain review over five identical shelf tickets",
            "suppress_allowed": False,
        }

    if lane == "quarantine":
        return {
            "recommendation": REC_DEFER,
            "label": LABELS[REC_DEFER],
            "reason": "Quarantine / data-quality lane — not a preferred shelf walk",
            "suppress_allowed": False,
        }

    hist = _audit_history_for_key(
        audits,
        store_id,
        sku_id,
        as_of=day,
        window_days=suppress_window_days,
    )
    n_checks = int(len(hist))
    # Outcomes that look like "walked, nothing actionable" or repeated fails
    clearish = 0
    if n_checks and "outcome" in hist.columns:
        oc = hist["outcome"].astype(str).str.lower()
        clearish = int(oc.str.contains("found|ok|present|no issue|correct", regex=True).sum())
        clearish += int(oc.str.contains("could not", regex=True).sum())

    if n_checks >= int(suppress_min_checks) and clearish >= max(2, int(suppress_min_checks) - 1):
        return {
            "recommendation": REC_SUPPRESS_REPEAT,
            "label": LABELS[REC_SUPPRESS_REPEAT],
            "reason": (
                f"{n_checks} checks in {suppress_window_days}d with repeated non-actionable outcomes — "
                "investigate root cause; manager can override"
            ),
            "suppress_allowed": True,
        }

    if recent and "found" in recent.lower():
        return {
            "recommendation": REC_DEFER,
            "label": LABELS[REC_DEFER],
            "reason": f"Recent check noted ({recent})",
            "suppress_allowed": False,
        }

    if float(value) >= float(high_value_rupees) or (pd.notna(risk) and float(risk) >= 70):
        return {
            "recommendation": REC_HIGH_PRIORITY,
            "label": LABELS[REC_HIGH_PRIORITY],
            "reason": "Elevated ₹ at risk and/or rank score — inspect soon",
            "suppress_allowed": False,
        }

    if pd.notna(rank) and int(rank) <= 12:
        return {
            "recommendation": REC_HIGH_PRIORITY,
            "label": LABELS[REC_HIGH_PRIORITY],
            "reason": "Upper half of store Top-20",
            "suppress_allowed": False,
        }

    return {
        "recommendation": REC_DEFER,
        "label": LABELS[REC_DEFER],
        "reason": "Lower list urgency — inspect if capacity remains",
        "suppress_allowed": False,
    }


def attach_recommendations(
    alerts: pd.DataFrame,
    *,
    audits: pd.DataFrame | None = None,
    as_of: pd.Timestamp | str | None = None,
    cspi_open_skus: set[str] | None = None,
    cspi_close_by_sku: dict[str, str] | None = None,
    count_now_ranks: int = 5,
    suppress_min_checks: int = 3,
    suppress_window_days: int = 14,
    high_value_rupees: float = 2000.0,
) -> pd.DataFrame:
    """Add recommendation / recommendation_label / recommendation_reason columns."""
    if alerts is None or alerts.empty:
        out = alerts.copy() if alerts is not None else pd.DataFrame()
        for c in ("recommendation", "recommendation_label", "recommendation_reason"):
            out[c] = []
        return out
    out = alerts.copy()
    day = as_of if as_of is not None else (out["date"].max() if "date" in out.columns else None)
    cspi_open_skus = cspi_open_skus or set()
    cspi_close_by_sku = cspi_close_by_sku or {}
    recs, labels, reasons = [], [], []
    for row in out.to_dict("records"):
        sku = str(row.get("sku_id", ""))
        ans = recommend_action(
            row,
            audits=audits,
            as_of=day,
            count_now_ranks=count_now_ranks,
            suppress_min_checks=suppress_min_checks,
            suppress_window_days=suppress_window_days,
            high_value_rupees=high_value_rupees,
            open_cspi=sku in cspi_open_skus,
            cspi_close_reason=cspi_close_by_sku.get(sku) or None,
        )
        recs.append(ans["recommendation"])
        labels.append(ans["label"])
        reasons.append(ans["reason"])
    out["recommendation"] = recs
    out["recommendation_label"] = labels
    out["recommendation_reason"] = reasons
    return out
