"""Phase 1 / 7 — Compare Top-8 membership vs frozen E0.

  py -3.11 scripts/compare_top8_membership.py --candidate path/to/alerts_or_top8.csv
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.e0_freeze import compare_shortlist_membership  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--baseline", default=str(ROOT / "reports" / "e0_freeze" / "LATEST" / "e0_top8_skus.csv"))
    ap.add_argument("--candidate", required=True, help="CSV or alerts parquet with date,store_id,sku_id,rank")
    ap.add_argument("--max-rank", type=int, default=8)
    args = ap.parse_args()
    base = Path(args.baseline)
    if not base.exists():
        print(f"Missing baseline {base}. Run freeze_e0_snapshot.py first.", file=sys.stderr)
        return 2
    b = pd.read_csv(base)
    cand_path = Path(args.candidate)
    if cand_path.suffix.lower() == ".parquet":
        c = pd.read_parquet(cand_path)
    else:
        c = pd.read_csv(cand_path)
    report = compare_shortlist_membership(b, c, max_rank=args.max_rank)
    print(json.dumps(report, indent=2))
    return 0 if report.get("unchanged_order") else 1


if __name__ == "__main__":
    raise SystemExit(main())
