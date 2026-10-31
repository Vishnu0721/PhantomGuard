"""P3–P7 / E2–E6 gated helpers (no full retrain)."""

from __future__ import annotations

import pandas as pd

from src.audit_labels import build_audit_training_frame
from src.confidence_lanes import LANE_COUNT_NOW, LANE_QUARANTINE, LANE_VERIFY, assign_confidence_lanes
from src.experiment_grid import apply_recipe, e2_early_objective_recipes
from src.holdout import tag_holdout_arms
from src.holdout_lift import measure_holdout_lift


def test_confidence_lanes_rank_policy():
    df = pd.DataFrame(
        [
            {"date": "2026-01-01", "store_id": "S1", "sku_id": "A", "rank": 1, "lane": "actionable", "risk_score": 90},
            {"date": "2026-01-01", "store_id": "S1", "sku_id": "B", "rank": 6, "lane": "actionable", "risk_score": 50},
            {"date": "2026-01-01", "store_id": "S1", "sku_id": "C", "rank": 2, "lane": "quarantine", "risk_score": 80},
        ]
    )
    out = assign_confidence_lanes(df, count_now_ranks=5)
    assert out.loc[0, "confidence_lane"] == LANE_COUNT_NOW
    assert out.loc[1, "confidence_lane"] == LANE_VERIFY
    assert out.loc[2, "confidence_lane"] == LANE_QUARANTINE


def test_e2_recipes_apply():
    recipes = e2_early_objective_recipes()
    assert any(r["id"].startswith("E2") for r in recipes)
    cfg = {"training": {"early_label_weight": {"enabled": True, "max_day": 3, "weight": 2.5}}, "ranking": {}}
    out = apply_recipe(cfg, recipes[0])
    assert out["_experiment_id"] == recipes[0]["id"]
    assert out["training"]["early_label_weight"]["weight"] == 2.0


def test_audit_label_frame_and_holdout_lift_empty():
    audits = pd.DataFrame(
        [
            {
                "id": 1,
                "alert_date": "2026-01-01",
                "store_id": "S1",
                "sku_id": "A",
                "outcome": "Confirmed phantom - shelf empty",
            },
            {
                "id": 2,
                "alert_date": "2026-01-01",
                "store_id": "S1",
                "sku_id": "B",
                "outcome": "Item found on shelf (false alert)",
            },
        ]
    )
    lab = build_audit_training_frame(audits)
    assert len(lab) == 2 and set(lab["is_phantom"]) == {0, 1}
    alerts = tag_holdout_arms(
        pd.DataFrame(
            [
                {"date": "2026-01-01", "store_id": "S1", "sku_id": "A", "alert_rank": 10},
                {"date": "2026-01-01", "store_id": "S1", "sku_id": "B", "alert_rank": 12},
            ]
        ),
        holdout_share=0.5,
        urgent_rank_max=5,
    )
    lift = measure_holdout_lift(alerts, audits)
    assert lift.get("available") in (True, False)  # available if arms overlap audits
