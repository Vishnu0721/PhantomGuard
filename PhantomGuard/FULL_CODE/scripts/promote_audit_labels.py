"""P5 / E4 — Promote reviewed inspection outcomes to a training-label CSV (manual).

  py -3.11 scripts/promote_audit_labels.py --config configs/real.yaml

Does NOT retrain. Review the CSV, then point training extras at it on a deliberate run.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.audit_labels import promote_audit_labels  # noqa: E402
from src.audit_service import AuditStore  # noqa: E402
from src.config import Paths, load_config, resolve  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=None)
    ap.add_argument("--min-rows", type=int, default=30)
    ap.add_argument("--out", default=None)
    args = ap.parse_args()
    cfg = load_config(args.config)
    paths = Paths.from_config(cfg)
    out = Path(args.out) if args.out else paths.outputs / "audit_labels_promoted.csv"
    store = AuditStore(resolve(cfg["app"]["audit_db"]))
    result = promote_audit_labels(store, out_path=out, min_rows=args.min_rows)
    print(json.dumps(result, indent=2))
    return 0 if result.get("ok") else 2


if __name__ == "__main__":
    raise SystemExit(main())
