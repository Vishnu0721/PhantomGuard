"""Phase 1 — Freeze E0 artifacts (never overwrites models/shipped).

  py -3.11 scripts/freeze_e0_snapshot.py --config configs/real.yaml
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.config import Paths, load_config, resolve  # noqa: E402
from src.e0_freeze import freeze_e0_bundle  # noqa: E402
from src.utils import read_json  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=None)
    ap.add_argument("--start", default="2026-06-04")
    ap.add_argument("--end", default="2026-09-02")
    args = ap.parse_args()
    cfg = load_config(args.config)
    paths = Paths.from_config(cfg)
    alerts_path = paths.processed / "alerts.parquet"
    if not alerts_path.exists():
        print(f"Missing {alerts_path}", file=sys.stderr)
        return 2
    alerts = pd.read_parquet(alerts_path)
    truth_path = resolve(Path(cfg["dataset"]["base_dir"]) / "dev_truth.csv")
    if not truth_path or not truth_path.exists():
        print("dev_truth.csv not found", file=sys.stderr)
        return 2
    truth = pd.read_csv(truth_path)
    scores = read_json(ROOT / "docs" / "public_dev_score.json", default={}) or {}
    live = paths.reports / "official_score_dev.json"
    if live.exists():
        scores = {**scores, **(read_json(live) or {})}

    shipped = ROOT / "models" / "shipped"
    manifest = freeze_e0_bundle(
        project_root=ROOT,
        alerts=alerts,
        truth=truth,
        shipped_dir=shipped,
        scores=scores,
        window_start=args.start,
        window_end=args.end,
    )
    # Sanity: local P@20 should be near official primary
    local_p20 = (manifest.get("shortlist_precision_local") or {}).get("precision_at_20")
    official = scores.get("primary_score")
    print(json.dumps(manifest, indent=2))
    if official is not None and local_p20 is not None:
        delta = abs(float(local_p20) - float(official))
        print(f"Official P@20={official:.4f}  local_recompute={float(local_p20):.4f}  |delta|={delta:.4f}")
        if delta > 0.02:
            print("WARNING: local recompute diverges from official > 2pp — check truth/store filter.",
                  file=sys.stderr)
    print("E0 freeze written under models/e0_freeze/ and reports/e0_freeze/ (shipped untouched).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
