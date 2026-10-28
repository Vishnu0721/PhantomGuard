"""Generate the SYNTHETIC development dataset.

    python scripts/generate_synthetic.py            # small: 100 SKUs x 5 stores
    python scripts/generate_synthetic.py --full     # brief scale: 800 SKUs x 25 stores
                                                    # (written to data/synthetic_full via configs/synthetic_full.yaml)
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.config import load_config, resolve  # noqa: E402
from src.synthetic import SyntheticSpec, generate  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default="configs/synthetic.yaml")
    ap.add_argument("--full", action="store_true", help="800 SKUs x 25 stores (about 11M rows)")
    ap.add_argument("--skus", type=int, default=None)
    ap.add_argument("--stores", type=int, default=None)
    ap.add_argument("--seed", type=int, default=7)
    args = ap.parse_args()
    if args.full and args.config == ap.get_default("config"):
        args.config = "configs/synthetic_full.yaml"     # never overwrite the small default dataset

    cfg = load_config(args.config)
    if not cfg["dataset"].get("is_synthetic"):
        sys.exit("Refusing to write synthetic data into a non-synthetic dataset directory.")
    out_dir = resolve(cfg["dataset"]["base_dir"])
    default_size = cfg["dataset"].get("synthetic_size", {"skus": 100, "stores": 5})
    n_skus, n_stores = (800, 25) if args.full else (default_size["skus"], default_size["stores"])
    spec = SyntheticSpec(n_skus=args.skus or n_skus, n_stores=args.stores or n_stores, seed=args.seed)
    print(f"Generating SYNTHETIC data: {spec.n_skus} SKUs x {spec.n_stores} stores -> {out_dir}")
    generate(spec, out_dir)


if __name__ == "__main__":
    main()
