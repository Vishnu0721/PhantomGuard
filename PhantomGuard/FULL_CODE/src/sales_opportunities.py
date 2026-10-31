"""Sales Opportunities — read-only underperformance hypotheses.

Uses only panel fields (sales, expected demand, stock, observation flags) plus optional
Physical Inspection outcomes. Does **not** train models, invent prices/placement claims,
or change the phantom ranking / submission pipeline.

Diagnosis table (from the Phase-3 brief):
  1. Sales << expected, stock > 0          → possible shelf availability → physical check
  2. Shelf verified OK, sales still weak   → price/visibility/demand hypothesis → review evidence
  3. Sales and expected both low           → weak demand → assortment / order review
  4. Sales missing or stale                → data issue → verify reporting
  5. Repeated verified theft/damage        → preventable loss → process review
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import numpy as np
import pandas as pd

# Outcomes that mean "shelf was OK / item was findable" — needed for row 2.
SHELF_OK_OUTCOMES = {
    "Item found on shelf (false alert)",
    "Item in backroom / misplaced",
}
# Outcomes that support preventable-loss follow-up (row 5).
LOSS_OUTCOMES = {
    "Confirmed phantom - shelf empty",
    "Damaged or expired stock found",
}

DIAGNOSES = {
    "shelf_availability": {
        "label": "Shelf check needed",
        "short": "Shelf check",
        "action": "Check shelf + backroom",
        "status": "Investigate",
    },
    "demand_or_merch": {
        "label": "Demand / merch review",
        "short": "Demand / merch",
        "action": "Review promo / placement",
        "status": "Review",
    },
    "weak_demand": {
        "label": "Weak demand",
        "short": "Weak demand",
        "action": "Review order / assortment",
        "status": "Plan",
    },
    "data_issue": {
        "label": "Data check",
        "short": "Data check",
        "action": "Verify reporting",
        "status": "Data check",
    },
    "preventable_loss": {
        "label": "Loss follow-up",
        "short": "Loss follow-up",
        "action": "Review handling",
        "status": "Follow up",
    },
}

# Tunable cuts — documented; not ML.
MIN_EXPECTED_WINDOW = 3.0  # need enough expected volume to call a gap
UNDERPERFORM_RATIO = 0.5  # actual < 50% of expected (observed days)
WEAK_DEMAND_EXPECTED = 1.0  # expected over window still tiny
MISSING_SHARE = 0.5  # half+ days without observed sales


def _f(row: Mapping[str, Any], key: str, default=np.nan):
    if hasattr(row, "get"):
        v = row.get(key, default)
    else:
        try:
            v = row[key]
        except Exception:
            v = default
    try:
        if v is None or (isinstance(v, float) and np.isnan(v)):
            return default
        return float(v)
    except (TypeError, ValueError):
        return default


def diagnose_opportunity(
    row: Mapping[str, Any],
    *,
    latest_outcome: str | None = None,
    n_loss_audits: int = 0,
) -> dict[str, str]:
    """Map evidence → diagnosis / action. Hypotheses only — never proven causes."""
    actual = _f(row, "actual_units", 0.0)
    expected = _f(row, "expected_units", 0.0)
    on_hand = _f(row, "on_hand_asof", np.nan)
    n_days = int(_f(row, "n_days", 0) or 0)
    n_missing = int(_f(row, "n_missing", 0) or 0)
    missing_share = (n_missing / n_days) if n_days else 1.0

    gap = max(expected - actual, 0.0)
    stock_bit = f" · stock {on_hand:.0f}" if not np.isnan(on_hand) else ""

    # 5 — repeated verified loss (audit evidence only; need ≥2 confirmed outcomes)
    if n_loss_audits >= 2:
        code = "preventable_loss"
        d = DIAGNOSES[code]
        return {
            "diagnosis_code": code,
            "diagnosis": d["label"],
            "recommended_action": d["action"],
            "status": d["status"],
            "evidence": f"{n_loss_audits} confirmed loss/phantom inspections{stock_bit}",
            "hypothesis_note": "Follow-up signal only — not proof of process failure.",
        }

    # 4 — data quality
    if n_days == 0 or missing_share >= MISSING_SHARE or (expected <= 0 and actual <= 0 and n_missing > 0):
        code = "data_issue"
        d = DIAGNOSES[code]
        return {
            "diagnosis_code": code,
            "diagnosis": d["label"],
            "recommended_action": d["action"],
            "status": d["status"],
            "evidence": f"Missing sales on {n_missing}/{n_days} days{stock_bit}",
            "hypothesis_note": "Incomplete reporting — don’t treat as weak demand yet.",
        }

    # 2 — shelf was verified present / findable, but sales still lag expected
    if (
        latest_outcome in SHELF_OK_OUTCOMES
        and expected >= MIN_EXPECTED_WINDOW
        and actual < expected * UNDERPERFORM_RATIO
    ):
        code = "demand_or_merch"
        d = DIAGNOSES[code]
        return {
            "diagnosis_code": code,
            "diagnosis": d["label"],
            "recommended_action": d["action"],
            "status": d["status"],
            "evidence": f"Shelf OK last check · sold {actual:.0f}/{expected:.0f} (gap {gap:.0f}){stock_bit}",
            "hypothesis_note": "Hypothesis only — not proven price/placement.",
        }

    # 3 — both actual and expected are low (slow / weak demand pattern)
    if expected < WEAK_DEMAND_EXPECTED and actual <= expected:
        code = "weak_demand"
        d = DIAGNOSES[code]
        return {
            "diagnosis_code": code,
            "diagnosis": d["label"],
            "recommended_action": d["action"],
            "status": d["status"],
            "evidence": f"Low expected {expected:.1f} · sold {actual:.1f}{stock_bit}",
            "hypothesis_note": "Model estimate of usual sales — confirm with category.",
        }

    # 1 — stock positive, sales well below expected → possible shelf gap
    if (
        not np.isnan(on_hand)
        and on_hand >= 1
        and expected >= MIN_EXPECTED_WINDOW
        and actual < expected * UNDERPERFORM_RATIO
    ):
        code = "shelf_availability"
        d = DIAGNOSES[code]
        return {
            "diagnosis_code": code,
            "diagnosis": d["label"],
            "recommended_action": d["action"],
            "status": d["status"],
            "evidence": f"Sold {actual:.0f}/{expected:.0f} (gap {gap:.0f}){stock_bit}",
            "hypothesis_note": "System stock ≠ proof on shelf.",
        }

    # Fallback — underperformed enough to be listed but pattern unclear
    code = "demand_or_merch" if expected >= MIN_EXPECTED_WINDOW else "weak_demand"
    d = DIAGNOSES[code]
    return {
        "diagnosis_code": code,
        "diagnosis": d["label"],
        "recommended_action": d["action"],
        "status": d["status"],
        "evidence": f"Sold {actual:.0f}/{expected:.0f} (gap {gap:.0f}){stock_bit}",
        "hypothesis_note": "Pattern unclear — verify before acting.",
    }


def enrich_opportunities(
    frame: pd.DataFrame,
    audits: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """Attach diagnosis columns; optionally blend latest audit outcome per store-SKU."""
    if frame is None or len(frame) == 0:
        return pd.DataFrame()
    out = frame.copy()
    out["store_id"] = out["store_id"].astype(str)
    out["sku_id"] = out["sku_id"].astype(str)

    latest_outcome: dict[tuple[str, str], str] = {}
    loss_counts: dict[tuple[str, str], int] = {}
    if audits is not None and len(audits):
        a = audits.copy()
        a["store_id"] = a["store_id"].astype(str)
        a["sku_id"] = a["sku_id"].astype(str)
        if "id" in a.columns:
            a = a.sort_values("id")
        for r in a.itertuples(index=False):
            key = (str(r.store_id), str(r.sku_id))
            outcome = getattr(r, "outcome", None)
            if outcome:
                latest_outcome[key] = str(outcome)
                if outcome in LOSS_OUTCOMES:
                    loss_counts[key] = loss_counts.get(key, 0) + 1

    rows = []
    for rec in out.to_dict("records"):
        key = (str(rec["store_id"]), str(rec["sku_id"]))
        rows.append(
            diagnose_opportunity(
                rec,
                latest_outcome=latest_outcome.get(key),
                n_loss_audits=loss_counts.get(key, 0),
            )
        )
    return pd.concat([out.reset_index(drop=True), pd.DataFrame(rows)], axis=1)


def gap_score(row: Mapping[str, Any]) -> float:
    """Sort key: positive expected−actual gap (observed days)."""
    return max(_f(row, "expected_units", 0.0) - _f(row, "actual_units", 0.0), 0.0)
