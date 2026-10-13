"""Run the full PhantomGuard pipeline.

    python scripts/run_pipeline.py                           # synthetic config
    python scripts/run_pipeline.py --config configs/real.yaml
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.pipeline import run  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=None)
    ap.add_argument("--skip-supervised", action="store_true")
    args = ap.parse_args()
    meta = run(args.config, skip_supervised=args.skip_supervised)
    print(f"\nPrimary detector: {meta['primary_detector']}  |  synthetic data: {meta['synthetic']}")
    print("Reports: reports/evaluation.md, reports/data_validation.md")


if __name__ == "__main__":
    main()
