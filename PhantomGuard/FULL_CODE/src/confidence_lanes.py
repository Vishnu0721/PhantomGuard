"""P4 / E3 — Confidence lanes for the daily shortlist (Count now / Verify / Quarantine).

Uses rank + score percentiles within each store-day — NOT a calibrated P(empty).
Official export `confidence` remains risk_score/100 unless evaluate.py rules change.
"""
from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

LANE_COUNT_NOW = "count_now"
LANE_VERIFY = "verify"
LANE_QUARANTINE = "quarantine"


def assign_confidence_lanes(
    alerts: pd.DataFrame,
    *,
    count_now_ranks: int = 5,
    score_col: str = "risk_score",
) -> pd.DataFrame:
    """Add `confidence_lane` on a Top-K alert frame.

    - quarantine: existing data-quality lane when present
    - count_now: rank <= count_now_ranks among actionable
    - verify: remaining actionable Top-K
    """
    if alerts is None or alerts.empty:
        out = alerts.copy() if alerts is not None else pd.DataFrame()
        out["confidence_lane"] = []
        return out
    out = alerts.copy()
    ranks = pd.to_numeric(out["rank"] if "rank" in out.columns else out.get("alert_rank"), errors="coerce")
    qmask = (
        out["lane"].astype(str).str.lower().eq(LANE_QUARANTINE)
        if "lane" in out.columns
        else pd.Series(False, index=out.index)
    )
    count_mask = (~qmask) & ranks.notna() & (ranks <= int(count_now_ranks))
    lanes = np.where(qmask, LANE_QUARANTINE, np.where(count_mask, LANE_COUNT_NOW, LANE_VERIFY))
    out["confidence_lane"] = lanes
    # Soft ordinal for UI sorting (optional)
    order = {LANE_COUNT_NOW: 0, LANE_VERIFY: 1, LANE_QUARANTINE: 2}
    out["confidence_lane_ord"] = out["confidence_lane"].map(order).fillna(9).astype(int)
    if score_col in out.columns:
        # Within store-day percentile of score (0=low, 1=high) — diagnostic only
        sc = pd.to_numeric(out[score_col], errors="coerce")
        out["score_pct_in_store_day"] = (
            out.assign(_sc=sc)
            .groupby(["date", "store_id"], sort=False)["_sc"]
            .rank(pct=True, method="average")
        )
    return out


def lane_summary(alerts: pd.DataFrame) -> dict[str, Any]:
    if alerts is None or alerts.empty or "confidence_lane" not in alerts.columns:
        return {"available": False}
    vc = alerts["confidence_lane"].value_counts().to_dict()
    return {
        "available": True,
        "count_now": int(vc.get(LANE_COUNT_NOW, 0)),
        "verify": int(vc.get(LANE_VERIFY, 0)),
        "quarantine": int(vc.get(LANE_QUARANTINE, 0)),
        "note": "Lanes are rank/score policy, not calibrated probabilities.",
    }
