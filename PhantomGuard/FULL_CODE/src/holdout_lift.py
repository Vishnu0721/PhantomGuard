"""P7 / E6 — Holdout lift measurement (treatment vs control among non-excluded arms).

Compares audit confirmation rates. Does not change ranking. Requires inspections logged.
"""
from __future__ import annotations

from typing import Any

import pandas as pd

from .audit_service import CONFIRMED, NOT_PHANTOM
from .holdout import ARM_CONTROL, ARM_EXCLUDED, ARM_TREATMENT


def measure_holdout_lift(
    alerts_with_arms: pd.DataFrame,
    audits: pd.DataFrame,
) -> dict[str, Any]:
    """Audit hit-rate by holdout_arm for keys present on the alert list."""
    if alerts_with_arms is None or alerts_with_arms.empty or "holdout_arm" not in alerts_with_arms.columns:
        return {"available": False, "reason": "no holdout arms on alerts"}
    if audits is None or len(audits) == 0:
        return {"available": False, "reason": "no audits yet — run a pilot week first"}

    a = alerts_with_arms.copy()
    a["store_id"] = a["store_id"].astype(str)
    a["sku_id"] = a["sku_id"].astype(str)
    if "date" in a.columns:
        a["alert_date"] = pd.to_datetime(a["date"]).dt.strftime("%Y-%m-%d")
    aud = audits.copy()
    aud["store_id"] = aud["store_id"].astype(str)
    aud["sku_id"] = aud["sku_id"].astype(str)
    aud["alert_date"] = aud["alert_date"].astype(str).str[:10]
    if "id" in aud.columns:
        aud = aud.sort_values("id").groupby(
            ["alert_date", "store_id", "sku_id"], as_index=False
        ).tail(1)

    merged = a.merge(
        aud[["alert_date", "store_id", "sku_id", "outcome"]],
        on=["alert_date", "store_id", "sku_id"],
        how="inner",
    )
    if merged.empty:
        return {"available": False, "reason": "no overlapping alert×audit keys"}

    def _rate(g: pd.DataFrame) -> dict[str, Any]:
        oc = g["outcome"].astype(str)
        actionable = oc.isin(CONFIRMED | NOT_PHANTOM)
        conf = oc.isin(CONFIRMED)
        n_act = int(actionable.sum())
        return {
            "n_audited": int(len(g)),
            "n_actionable": n_act,
            "n_confirmed": int(conf.sum()),
            "audit_precision": (float(conf.sum()) / n_act) if n_act else None,
        }

    by_arm = {}
    for arm, g in merged.groupby("holdout_arm"):
        by_arm[str(arm)] = _rate(g)

    treat = by_arm.get(ARM_TREATMENT) or {}
    ctrl = by_arm.get(ARM_CONTROL) or {}
    lift = None
    if treat.get("audit_precision") is not None and ctrl.get("audit_precision") is not None:
        lift = float(treat["audit_precision"]) - float(ctrl["audit_precision"])

    return {
        "available": True,
        "by_arm": by_arm,
        "precision_lift_treatment_minus_control": lift,
        "excluded_note": f"{ARM_EXCLUDED} always actioned — not used for lift claim",
        "n_overlap": int(len(merged)),
    }
