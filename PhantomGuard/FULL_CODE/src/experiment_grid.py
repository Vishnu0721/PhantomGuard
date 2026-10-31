"""P3 / E2 + P6 / E5 — experiment grids (config recipes only).

Does not train. Scripts apply a recipe to a config dict, then the operator runs
`run_pipeline.py` + `score_dev_window.py` once per kept candidate.
Selection metric: injection store-day P@K (never public-dev alone).
"""

from __future__ import annotations

import copy
from typing import Any


def e2_early_objective_recipes() -> list[dict[str, Any]]:
    """One-lever-at-a-time early catch experiments (after E1 features land in a retrain)."""
    return [
        {
            "id": "E2a_early_w2.0_d2",
            "training": {"early_label_weight": {"enabled": True, "max_day": 2, "weight": 2.0}},
        },
        {
            "id": "E2b_early_w3.5_d3",
            "training": {"early_label_weight": {"enabled": True, "max_day": 3, "weight": 3.5}},
        },
        {
            "id": "E2c_class_weight_10",
            "training": {"class_weight": 10},
        },
        {
            "id": "E2d_class_weight_20",
            "training": {"class_weight": 20},
        },
        {
            "id": "E2e_graded_ltr_flag",
            "training": {"objective": "graded_lambdarank_experiment"},
            "note": "Keep only if injection P@K beats binary by margin in train_model report.",
        },
        {
            "id": "E2f_strata_15_5_floor0.90",
            "ranking": {
                "list_strata": {
                    "enabled": True,
                    "safe_slots": 15,
                    "early_slots": 5,
                    "early": {"min_score_ratio_vs_safe_tail": 0.90},
                }
            },
            "note": "Soft strata tweak only after E2a–d; kill if public P@20 < 0.41.",
        },
    ]


def phase5_class_weight_recipes() -> list[dict[str, Any]]:
    """Shortlist plan Phase 5 — scale_pos_weight grid (select on injection P@K + public P@20)."""
    return [{"id": f"CW_{w}", "training": {"class_weight": w}} for w in (1, 2, 4, 8, 16, "balanced")]


def feature_pack_recipes() -> list[dict[str, Any]]:
    """Shortlist plan Phase 3–4 — enable packs one group at a time (after E0 freeze)."""
    return [
        {
            "id": "FP_E1_rolling_only",
            "features": {
                "inventory_pack": False,
                "demand_pack": False,
                "peer_pack": False,
            },
        },
        {
            "id": "FP_inventory",
            "features": {
                "inventory_pack": True,
                "demand_pack": False,
                "peer_pack": False,
            },
        },
        {
            "id": "FP_demand",
            "features": {
                "inventory_pack": False,
                "demand_pack": True,
                "peer_pack": False,
            },
        },
        {
            "id": "FP_peer",
            "features": {
                "inventory_pack": False,
                "demand_pack": False,
                "peer_pack": True,
            },
        },
        {
            "id": "FP_combined",
            "features": {
                "inventory_pack": True,
                "demand_pack": True,
                "peer_pack": True,
            },
        },
    ]


def e5_algo_bakeoff_recipes() -> list[dict[str, Any]]:
    """Placeholder recipes — backends require optional deps; default stays lightgbm."""
    return [
        {"id": "E5_lightgbm", "training": {"classifier_backend": "lightgbm"}},
        {
            "id": "E5_xgboost",
            "training": {"classifier_backend": "xgboost"},
            "note": "Requires xgboost installed; skip if ImportError.",
        },
        {
            "id": "E5_catboost",
            "training": {"classifier_backend": "catboost"},
            "note": "Requires catboost installed; skip if ImportError.",
        },
    ]


def apply_recipe(cfg: dict, recipe: dict[str, Any]) -> dict:
    """Deep-merge training/ranking/features keys from recipe into a config copy."""
    out = copy.deepcopy(cfg)
    for section in ("training", "ranking", "ops", "features"):
        if section not in recipe:
            continue
        if section == "features" and isinstance(recipe[section], dict):
            base = out.setdefault("features", {})
            base.update(copy.deepcopy(recipe[section]))
            continue
        if isinstance(recipe[section], dict):
            base = out.setdefault(section, {})
            for k, v in recipe[section].items():
                if isinstance(v, dict) and isinstance(base.get(k), dict):
                    merged = copy.deepcopy(base[k])
                    merged.update(v)
                    base[k] = merged
                else:
                    base[k] = copy.deepcopy(v)
    out["_experiment_id"] = recipe.get("id")
    return out
