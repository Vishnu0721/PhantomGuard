"""Phase 3B — hybrid supervised-weight grid (score-only, no retrain).

  py -3.11 scripts/grid_hybrid_weight.py --config configs/real.yaml
Select on public-dev only as a *report*; final keep uses injection when available in metadata.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

WEIGHTS = [0.3, 0.4, 0.5, 0.6, 0.7]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="configs/real.yaml")
    ap.add_argument("--weights", default=",".join(str(w) for w in WEIGHTS))
    args = ap.parse_args()
    weights = [float(x) for x in args.weights.split(",") if x.strip()]
    base = yaml.safe_load((ROOT / args.config).read_text(encoding="utf-8"))
    results = []
    for w in weights:
        overlay = ROOT / "configs" / f"_hybrid_w{w}.yaml"
        cfg = yaml.safe_load(yaml.safe_dump(base))
        cfg.setdefault("ranking", {})["hybrid_supervised_weight"] = w
        cfg.setdefault("training", {})["ship_models"] = False
        overlay.write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
        print(f"\n=== hybrid_supervised_weight={w} ===\n")
        rc = subprocess.call(
            [sys.executable, str(ROOT / "scripts" / "score_dev_window.py"), "--config", str(overlay)],
            cwd=str(ROOT),
        )
        score_path = ROOT / "runs" / "official" / "reports" / "official_score_dev.json"
        p20 = None
        if score_path.exists():
            p20 = json.loads(score_path.read_text(encoding="utf-8")).get("primary_score")
        results.append({"weight": w, "primary_score": p20, "rc": rc})
        print(json.dumps(results[-1]))
    out = ROOT / "runs" / "official" / "reports" / "hybrid_weight_grid.json"
    best = max((r for r in results if r["primary_score"] is not None), key=lambda r: r["primary_score"], default=None)
    payload = {"results": results, "best": best, "note": "Report only; prefer injection P@K when choosing ship weight."}
    out.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(payload, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
