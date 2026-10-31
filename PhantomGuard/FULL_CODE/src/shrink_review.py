"""Shrink / loss review — audit-confirmed system vs physical counts only.

S0 product rules:
  * Variance exists only when a manager entered a count (units_found or corrected_on_hand).
  * Never invent daily physical stock or multi-day POS>physical series.
  * Positive variance (system − counted > 0) is a shortage gap — theft is one possible cause,
    never a verdict. Cause hints stay unconfirmed.
  * Does not change ranking, training, or submission.

S1: build a review table from audits ⨝ alert rows (for system on_hand / product / cause hint).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import numpy as np
import pandas as pd

from .alert_status import derive_alert_status
from .audit_service import CONFIRMED, _count

# Review statuses (ops display only).
STATUS_INVESTIGATE = "investigate"
STATUS_UNDER_REVIEW = "under_review"
STATUS_RESOLVED = "resolved"
STATUS_OK = "ok"

STATUS_LABELS = {
    STATUS_INVESTIGATE: "Investigate",
    STATUS_UNDER_REVIEW: "Under review",
    STATUS_RESOLVED: "Resolved",
    STATUS_OK: "OK",
}

DISCLAIMER = (
    "Physical counts come only from Physical Inspection. Variance is system stock minus counted "
    "units — unconfirmed as theft until loss prevention reviews. No daily physical feed in the pack."
)


def physical_count_from_audit(row: Mapping[str, Any]) -> float | None:
    """Prefer corrected store-wide count; else shelf units_found. Missing ≠ 0."""
    corrected = _count(row.get("corrected_on_hand") if hasattr(row, "get") else None)
    if corrected is None and hasattr(row, "__getitem__"):
        try:
            corrected = _count(row["corrected_on_hand"])
        except Exception:
            corrected = None
    if corrected is not None:
        return corrected
    found = _count(row.get("units_found") if hasattr(row, "get") else None)
    if found is None and hasattr(row, "__getitem__"):
        try:
            found = _count(row["units_found"])
        except Exception:
            found = None
    return found


def stock_variance(system_on_hand, physical) -> float | None:
    """system − physical. Positive ⇒ system shows more than counted (shortage gap)."""
    stock, counted = _count(system_on_hand), _count(physical)
    if stock is None or counted is None:
        return None
    return float(stock - counted)


def shrink_status(
    *,
    outcome: Any,
    follow_up_needed: Any = False,
    action_taken: Any = None,
    variance: float | None,
) -> str | None:
    """Map audit + variance → review status. None if no countable variance.

    Shortage (variance > 0): investigate if confirmed empty/damage; under_review if follow-up
    or inspected; resolved if closed. Variance ≤ 0 → ok. Never labels theft.
    """
    if variance is None:
        return None
    if variance <= 0:
        return STATUS_OK
    alert_st = derive_alert_status(outcome, follow_up_needed, action_taken)
    out = "" if outcome is None or (isinstance(outcome, float) and pd.isna(outcome)) else str(outcome).strip()
    if alert_st == "Closed":
        return STATUS_RESOLVED
    if alert_st == "Follow-up":
        return STATUS_UNDER_REVIEW
    if out in CONFIRMED:
        return STATUS_INVESTIGATE
    if alert_st == "Inspected":
        return STATUS_UNDER_REVIEW
    return STATUS_INVESTIGATE


def build_shrink_review(
    audits: pd.DataFrame | None,
    alerts: pd.DataFrame | None,
) -> pd.DataFrame:
    """One row per latest counted audit (store×sku×alert_date), joined to alert system stock.

    Rows without a physical count are omitted (cannot compute variance honestly).
    """
    empty_cols = [
        "alert_date",
        "store_id",
        "sku_id",
        "product_name",
        "system_on_hand",
        "physical_count",
        "variance",
        "variance_units",
        "outcome",
        "status",
        "status_label",
        "cause_hint",
        "follow_up_needed",
        "action_taken",
        "unit_price",
        "gap_rupees",
        "audit_id",
        "count_source",
        "theft_claim",
    ]
    if audits is None or len(audits) == 0:
        return pd.DataFrame(columns=empty_cols)

    a = audits.copy()
    a["store_id"] = a["store_id"].astype(str)
    a["sku_id"] = a["sku_id"].astype(str)
    if "id" in a.columns:
        a = a.sort_values("id")
    latest = a.groupby(["alert_date", "store_id", "sku_id"], as_index=False).tail(1)

    physical = latest.apply(physical_count_from_audit, axis=1)
    # Avoid leading underscore: itertuples drops/_mangles those names.
    latest = latest.assign(physical_qty=physical)
    latest = latest[latest["physical_qty"].notna()].copy()
    if latest.empty:
        return pd.DataFrame(columns=empty_cols)

    # Join system on_hand / product / cause from alerts on the same alert day when possible.
    sys_cols = ["date", "store_id", "sku_id", "on_hand", "product_name", "unit_price"]
    cause_col = None
    if alerts is not None and len(alerts):
        al = alerts.copy()
        al["store_id"] = al["store_id"].astype(str)
        al["sku_id"] = al["sku_id"].astype(str)
        al["date"] = pd.to_datetime(al["date"]).dt.strftime("%Y-%m-%d")
        for c in ("possible_cause_label", "possible_cause_code"):
            if c in al.columns:
                cause_col = c
                break
        keep = [c for c in sys_cols + ([cause_col] if cause_col else []) if c in al.columns]
        al = al[keep].drop_duplicates(["date", "store_id", "sku_id"], keep="last")
        latest["alert_date"] = latest["alert_date"].astype(str).str[:10]
        merged = latest.merge(
            al.rename(columns={"date": "alert_date", "on_hand": "system_on_hand"}),
            on=["alert_date", "store_id", "sku_id"],
            how="left",
        )
    else:
        merged = latest.copy()
        merged["system_on_hand"] = np.nan
        merged["product_name"] = ""
        merged["unit_price"] = np.nan

    if "system_on_hand" not in merged.columns:
        merged["system_on_hand"] = np.nan
    if "product_name" not in merged.columns:
        merged["product_name"] = ""

    rows = []
    for r in merged.itertuples(index=False):
        phys = float(r.physical_qty)
        system = getattr(r, "system_on_hand", None)
        var = stock_variance(system, phys)
        if var is None:
            continue
        outcome = getattr(r, "outcome", None)
        follow = getattr(r, "follow_up_needed", 0)
        action = getattr(r, "action_taken", None)
        status = shrink_status(
            outcome=outcome,
            follow_up_needed=follow,
            action_taken=action,
            variance=var,
        )
        corrected = _count(getattr(r, "corrected_on_hand", None))
        count_source = "corrected_on_hand" if corrected is not None else "units_found"
        price = _count(getattr(r, "unit_price", None))
        gap_inr = max(var, 0.0) * price if price is not None and var is not None else None
        cause = ""
        if cause_col and hasattr(r, cause_col):
            cause = getattr(r, cause_col) or ""
        rows.append(
            {
                "alert_date": str(r.alert_date)[:10],
                "store_id": str(r.store_id),
                "sku_id": str(r.sku_id),
                "product_name": getattr(r, "product_name", "") or "",
                "system_on_hand": float(_count(system)) if _count(system) is not None else np.nan,
                "physical_count": phys,
                "variance": var,
                "variance_units": var,
                "outcome": outcome,
                "status": status,
                "status_label": STATUS_LABELS.get(status or "", status),
                "cause_hint": str(cause) if cause else "",
                "follow_up_needed": int(follow or 0),
                "action_taken": action,
                "unit_price": price if price is not None else np.nan,
                "gap_rupees": gap_inr if gap_inr is not None else np.nan,
                "audit_id": getattr(r, "id", None),
                "count_source": count_source,
                "theft_claim": False,  # never auto-claim theft
            }
        )
    if not rows:
        return pd.DataFrame(columns=empty_cols)
    out = pd.DataFrame(rows)
    return out.sort_values(["variance", "alert_date"], ascending=[False, False]).reset_index(drop=True)


def shrink_summary(review: pd.DataFrame) -> dict:
    """KPI counts for the Shrink Review page."""
    if review is None or len(review) == 0:
        return {
            "available": False,
            "n_discrepancies": 0,
            "n_confirmed_shortages": 0,
            "n_under_review": 0,
            "n_resolved": 0,
            "n_ok": 0,
            "disclaimer": DISCLAIMER,
        }
    v = pd.to_numeric(review["variance"], errors="coerce")
    disc = review[v > 0]
    return {
        "available": True,
        "n_discrepancies": int(len(disc)),
        "n_confirmed_shortages": int((review["status"] == STATUS_INVESTIGATE).sum()),
        "n_under_review": int((review["status"] == STATUS_UNDER_REVIEW).sum()),
        "n_resolved": int((review["status"] == STATUS_RESOLVED).sum()),
        "n_ok": int((review["status"] == STATUS_OK).sum()),
        "disclaimer": DISCLAIMER,
    }


def latest_count_snapshot(
    audits: pd.DataFrame | None,
    *,
    store_id: str,
    sku_id: str,
    system_on_hand=None,
) -> dict:
    """For SKU / queue detail: latest count for one store×SKU (any alert_date)."""
    base = {
        "available": False,
        "physical_count": None,
        "system_on_hand": _count(system_on_hand),
        "variance": None,
        "status": None,
        "status_label": None,
        "outcome": None,
        "alert_date": None,
        "count_source": None,
        "note": "Physical: not counted yet — record a check on Physical Inspection.",
    }
    if audits is None or len(audits) == 0:
        return base
    a = audits.copy()
    a["store_id"] = a["store_id"].astype(str)
    a["sku_id"] = a["sku_id"].astype(str)
    m = a[(a["store_id"] == str(store_id)) & (a["sku_id"] == str(sku_id))]
    if m.empty:
        return base
    if "id" in m.columns:
        m = m.sort_values("id")
    row = m.iloc[-1]
    phys = physical_count_from_audit(row)
    if phys is None:
        return base
    system = _count(system_on_hand)
    var = stock_variance(system, phys)
    status = shrink_status(
        outcome=row.get("outcome"),
        follow_up_needed=row.get("follow_up_needed", 0),
        action_taken=row.get("action_taken"),
        variance=var,
    )
    corrected = _count(row.get("corrected_on_hand"))
    return {
        "available": True,
        "physical_count": phys,
        "system_on_hand": system,
        "variance": var,
        "status": status,
        "status_label": STATUS_LABELS.get(status or "", status),
        "outcome": row.get("outcome"),
        "alert_date": str(row.get("alert_date", ""))[:10],
        "count_source": "corrected_on_hand" if corrected is not None else "units_found",
        "note": DISCLAIMER,
    }
