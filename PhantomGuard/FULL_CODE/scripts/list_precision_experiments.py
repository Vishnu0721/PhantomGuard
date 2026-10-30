"""List gated E2 / E5 experiment recipes (does not train).

  py -3.11 scripts/list_precision_experiments.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.experiment_grid import (  # noqa: E402
    e2_early_objective_recipes,
    e5_algo_bakeoff_recipes,
    feature_pack_recipes,
    phase5_class_weight_recipes,
)


def _dump(title: str, recipes: list) -> None:
    print(f"=== {title} ===")
    for r in recipes:
        print(json.dumps(
            {"id": r["id"], "note": r.get("note"), "patch": {k: r[k] for k in r if k not in ("id", "note")}},
            indent=2,
        ))


def main() -> int:
    _dump("Phase 3–4 feature packs (after E0 freeze; one group at a time)", feature_pack_recipes())
    _dump("Phase 5 class weights (select on injection P@K)", phase5_class_weight_recipes())
    _dump("E2 early-objective (AFTER feature-pack retrain scores)", e2_early_objective_recipes())
    _dump("E5 algo bake-off (optional deps; same features/splits)", e5_algo_bakeoff_recipes())
    print(
        "\nOrder: freeze E0 → FP analysis → enable one feature pack → copy models to "
        "models/experiments/<id>/ → run_pipeline + score_dev_window → class-weight grid → "
        "protected Top-8 merge → log in docs/EXPERIMENT_LOG.md. Never overwrite models/shipped."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
