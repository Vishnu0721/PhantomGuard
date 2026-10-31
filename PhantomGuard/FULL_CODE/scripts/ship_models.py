"""Export trained models into FULL_CODE/models/shipped/ as LightGBM text + JSON (no pickle).

    py -3.11 scripts/run_pipeline.py --config configs/real.yaml
    py -3.11 scripts/ship_models.py --config configs/real.yaml

Inference-only:

    py -3.11 scripts/run_pipeline.py --config configs/real.yaml --inference-only

If shipped/ is empty (fresh clone), restore from a trained run:

    py -3.11 scripts/fetch_shipped_models.py --from-dir runs/official/models
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.config import Paths, load_config  # noqa: E402
from src.pipeline import ship_models_from_run  # noqa: E402
from src.utils import read_json  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=None)
    args = ap.parse_args()
    cfg = load_config(args.config)
    paths = Paths.from_config(cfg)
    meta = read_json(paths.metadata)
    if not meta:
        sys.exit(f"No metadata at {paths.metadata}; run the pipeline first.")
    demand = paths.models / "demand_state.pkl"
    demand_json = paths.models / "demand_state.json"
    if not demand.exists() and not demand_json.exists():
        sys.exit(f"Missing demand artifacts under {paths.models}")
    dest = ship_models_from_run(paths, meta)
    print(f"Shipped models -> {dest}")
    for name in (
        "demand_state.json",
        "demand_lgbm.txt",
        "pre70/PhantomGuard_Model.txt",
        "pre70/PhantomGuard_Feature_Schema.json",
        "ship_meta.json",
    ):
        p = dest / name
        print(f"  {'OK' if p.exists() else 'MISSING'}: {p}")


if __name__ == "__main__":
    main()
