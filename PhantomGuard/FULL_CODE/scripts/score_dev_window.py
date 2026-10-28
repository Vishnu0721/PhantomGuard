"""Local self-check on public TalentAP labels (dev window only).

Hidden test labels are not in the pack. This script exports predictions for
2026-06-04 → 2026-09-02 and runs the official evaluate.py against data/raw/dev_truth.csv.

    py -3.11 scripts/score_dev_window.py --config configs/real.yaml
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.config import Paths, load_config, resolve  # noqa: E402
from src.pipeline import export_predictions  # noqa: E402
from src.ranking import rank_top_k  # noqa: E402
from src.utils import read_json  # noqa: E402

import pandas as pd  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser(description="Score the public dev window with official evaluate.py")
    ap.add_argument("--config", default=None)
    ap.add_argument("--start", default="2026-06-04")
    ap.add_argument("--end", default="2026-09-02")
    ap.add_argument("--out", default="outputs/submission/R1_predictions_dev.csv")
    args = ap.parse_args()

    cfg = load_config(args.config)
    paths = Paths.from_config(cfg)
    meta = read_json(paths.metadata)
    if not meta or not paths.scored_panel.exists():
        sys.exit("Run scripts/run_pipeline.py first so scored_panel.parquet exists.")

    det = meta["primary_detector"]
    p = pd.read_parquet(paths.scored_panel)
    start, end = pd.Timestamp(args.start), pd.Timestamp(args.end)
    p = p[(p["date"] >= start) & (p["date"] <= end)]
    alerts = rank_top_k(p, det, int(cfg["ranking"]["top_k"]))
    out = paths.root / args.out if not Path(args.out).is_absolute() else Path(args.out)
    # Prefer official export columns when present on the config.
    export_cfg = dict(cfg)
    export_cfg["export"] = {
        "path": str(out.relative_to(paths.root) if out.is_relative_to(paths.root) else out),
        "columns": {
            "date": "date", "store_id": "store_id", "sku_id": "sku_id",
            "rank": "rank", "confidence": "confidence", "reason": "reasons",
        },
    }
    export_predictions(alerts, export_cfg, out)
    print(f"Wrote {len(alerts):,} rows -> {out}")

    truth = resolve(Path(cfg["dataset"]["base_dir"]) / "dev_truth.csv")
    evaluator = resolve(cfg["evaluation"]["official_evaluator_path"])
    if not evaluator.exists():
        sys.exit(f"Official evaluator not found: {evaluator}")
    if not truth or not truth.exists():
        sys.exit(f"dev_truth.csv not found under {cfg['dataset']['base_dir']}")
    score_out = paths.reports / "official_score_dev.json"
    score_out.parent.mkdir(parents=True, exist_ok=True)
    cmd = [sys.executable, str(evaluator),
           "--submission", str(out), "--truth", str(truth), "--out", str(score_out)]
    print("Running:", " ".join(cmd))
    proc = subprocess.run(cmd, capture_output=True, text=True, cwd=str(evaluator.parent))
    print(proc.stdout)
    if proc.stderr:
        print(proc.stderr, file=sys.stderr)
    print(f"Saved score JSON -> {score_out}")
    sys.exit(proc.returncode)


if __name__ == "__main__":
    main()
