"""Phase 7 — Build Top-20 = E0 Top-8 + best 12 from a candidate list.

  py -3.11 scripts/apply_protected_shortlist.py --candidate runs/official/data/processed/alerts.parquet

Does not overwrite E0. Writes reports/protected_shortlist_top20.csv and membership gate JSON.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.config import Paths, load_config  # noqa: E402
from src.protected_shortlist import assert_head_unchanged, merge_protected_shortlist  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=None)
    ap.add_argument("--baseline", default=None)
    ap.add_argument("--candidate", required=True)
    ap.add_argument("--protect-k", type=int, default=8)
    ap.add_argument("--k", type=int, default=20)
    args = ap.parse_args()
    cfg = load_config(args.config)
    paths = Paths.from_config(cfg)
    ps = (cfg.get("ranking") or {}).get("protected_shortlist") or {}
    baseline_path = Path(args.baseline or ps.get("baseline_top8_csv") or "reports/e0_freeze/LATEST/e0_top8_skus.csv")
    if not baseline_path.is_absolute():
        baseline_path = ROOT / baseline_path
    if not baseline_path.exists():
        print(f"Missing baseline {baseline_path}. Run freeze_e0_snapshot.py first.", file=sys.stderr)
        return 2
    base = pd.read_csv(baseline_path)
    cand_path = Path(args.candidate)
    cand = pd.read_parquet(cand_path) if cand_path.suffix.lower() == ".parquet" else pd.read_csv(cand_path)
    merged = merge_protected_shortlist(base, cand, k=args.k, protect_k=args.protect_k)
    gate = assert_head_unchanged(base, merged, protect_k=args.protect_k)
    out = paths.reports / "protected_shortlist_top20.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    merged.to_csv(out, index=False)
    (paths.reports / "protected_shortlist_gate.json").write_text(json.dumps(gate, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"rows": len(merged), "out": str(out), "gate": gate}, indent=2))
    return 0 if gate.get("pass") else 1


if __name__ == "__main__":
    raise SystemExit(main())
