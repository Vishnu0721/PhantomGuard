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
    # Soft RAM reminder for the official ~8M-row pack (does not stop the run).
    try:
        import psutil  # optional
        free_gb = psutil.virtual_memory().available / (1024 ** 3)
        print(f"Free RAM ≈ {free_gb:.1f} GB. For configs/real.yaml, close Streamlit and aim for 10+ GB free.")
        if free_gb < 6:
            print("WARNING: low free memory — the official pipeline may become very slow or fail.")
    except Exception:
        print("Tip: close Streamlit before the official pipeline; plan for ~10+ GB free RAM.")
    meta = run(args.config, skip_supervised=args.skip_supervised)
    print(f"\nPrimary detector: {meta['primary_detector']}  |  synthetic data: {meta['synthetic']}")
    print("Reports: reports/evaluation.md, reports/data_validation.md")


if __name__ == "__main__":
    main()
