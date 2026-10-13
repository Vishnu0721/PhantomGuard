"""Run the OFFICIAL challenge evaluator on the exported predictions, if it is present.

The official script is called unchanged as a subprocess; this project never re-implements it.
Arguments are configured in evaluation.official_evaluator_args ({predictions} is substituted).
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.config import Paths, load_config, resolve  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=None)
    ap.add_argument("--predictions", default=None)
    args = ap.parse_args()
    cfg = load_config(args.config)
    paths = Paths.from_config(cfg)
    evaluator = resolve(cfg["evaluation"]["official_evaluator_path"])
    preds = Path(args.predictions) if args.predictions else paths.root / cfg["export"]["path"]
    if not evaluator.exists():
        print(f"Official evaluator not found at {evaluator}.\n"
              "Copy the supplied evaluate.py there (unchanged) and set evaluation.official_evaluator_args.")
        sys.exit(2)
    if not preds.exists():
        sys.exit(f"Predictions not found: {preds}. Run scripts/export_predictions.py first.")
    cmd = [sys.executable, str(evaluator)] + [a.replace("{predictions}", str(preds))
                                               for a in cfg["evaluation"]["official_evaluator_args"]]
    print("Running:", " ".join(cmd))
    proc = subprocess.run(cmd, capture_output=True, text=True, cwd=evaluator.parent)
    out = proc.stdout + ("\n[stderr]\n" + proc.stderr if proc.stderr else "")
    print(out)
    target = paths.reports / "official_evaluator_output.txt"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(out, encoding="utf-8")
    print(f"Saved to {target}")
    sys.exit(proc.returncode)


if __name__ == "__main__":
    main()
