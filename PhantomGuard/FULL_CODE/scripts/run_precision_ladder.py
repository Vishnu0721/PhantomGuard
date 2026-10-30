"""Gated precision ladder (Phases 1C–5). Never overwrites models/shipped unless --promote.

  # Score-only after ranking/config change (1A):
  py -3.11 scripts/score_dev_window.py --config configs/real.yaml

  # One feature-pack retrain (ships to models/experiments/<id>/ only):
  py -3.11 scripts/run_precision_ladder.py --step FP_inventory

  # Class-weight on current config winner:
  py -3.11 scripts/run_precision_ladder.py --step CW_4

  # Promote ONLY after official P@20 >= 0.60:
  py -3.11 scripts/run_precision_ladder.py --promote-if-gate

Kill rules (default):
  public P@20 < 0.41 → kill
  public P@20 < e0_p20 - 0.015 on a feature step → kill that pack
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.experiment_grid import (  # noqa: E402
    apply_recipe,
    feature_pack_recipes,
    phase5_class_weight_recipes,
)

E0_P20 = 0.433052
KILL_ABS = 0.41
KEEP_MARGIN_VS_E0 = -0.015  # allow tiny noise; kill if worse than E0-1.5pp on pack steps


def _recipes() -> dict[str, dict]:
    out = {}
    for r in feature_pack_recipes():
        out[r["id"]] = r
    for r in phase5_class_weight_recipes():
        out[r["id"]] = r
    out["E2b_early"] = {
        "id": "E2b_early",
        "training": {"early_label_weight": {"enabled": True, "max_day": 3, "weight": 2.5}},
    }
    out["E2c_ltr_flag"] = {
        "id": "E2c_ltr_flag",
        "training": {"objective": "graded_lambdarank_experiment"},
        "note": "Keep only if injection P@K beats binary.",
    }
    return out


def _write_overlay(recipe: dict, path: Path) -> Path:
    base = yaml.safe_load((ROOT / "configs" / "real.yaml").read_text(encoding="utf-8"))
    # Paths / dataset keys come from real.yaml; merge recipe carefully.
    from src.config import load_config
    cfg = apply_recipe(load_config(str(ROOT / "configs" / "real.yaml")), recipe)
    cfg["training"] = dict(cfg.get("training") or {})
    cfg["training"]["ship_models"] = False  # hard guard
    # Drop internal keys load_config adds
    clean = {k: v for k, v in cfg.items() if not str(k).startswith("_")}
    # Preserve structure: write full overlay by starting from base file text merge
    for section in ("features", "training", "ranking"):
        if section in recipe or section in clean:
            base[section] = clean.get(section, base.get(section))
    base.setdefault("training", {})["ship_models"] = False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(base, sort_keys=False), encoding="utf-8")
    return path


def _read_public_p20() -> float | None:
    p = ROOT / "runs" / "official" / "reports" / "official_score_dev.json"
    if not p.exists():
        return None
    data = json.loads(p.read_text(encoding="utf-8"))
    v = data.get("primary_score")
    return float(v) if v is not None else None


def _archive_models(exp_id: str) -> Path:
    dest = ROOT / "models" / "experiments" / exp_id
    dest.mkdir(parents=True, exist_ok=True)
    src_dir = ROOT / "runs" / "official" / "models"
    # Prefer run models; also copy project models if used
    for base in (src_dir, ROOT / "models"):
        for name in ("supervised.pkl", "demand_state.pkl", "metadata.json"):
            src = base / name
            if src.exists():
                shutil.copy2(src, dest / name)
    meta = {
        "experiment_id": exp_id,
        "archived_at": datetime.now(timezone.utc).isoformat(),
        "note": "Not shipped. Promote only via --promote-if-gate after P@20 >= 0.60.",
    }
    (dest / "experiment_meta.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    return dest


def _log(step: str, payload: dict) -> None:
    log_path = ROOT / "docs" / "PRECISION_LADDER_LOG.jsonl"
    row = {"step": step, "at": datetime.now(timezone.utc).isoformat(), **payload}
    with log_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row) + "\n")
    print(json.dumps(row, indent=2))


def run_step(step: str, *, skip_pipeline: bool = False) -> int:
    recipes = _recipes()
    if step not in recipes:
        print(f"Unknown step {step}. Choose from: {sorted(recipes)}", file=sys.stderr)
        return 2
    recipe = recipes[step]
    overlay = ROOT / "configs" / "_ladder_overlay.yaml"
    _write_overlay(recipe, overlay)
    before = _read_public_p20()

    if not skip_pipeline:
        import subprocess
        print(f"\n=== PIPELINE {step} (ship_models=false) ===\n")
        rc = subprocess.call(
            [sys.executable, str(ROOT / "scripts" / "run_pipeline.py"), "--config", str(overlay)],
            cwd=str(ROOT),
        )
        if rc != 0:
            _log(step, {"status": "pipeline_failed", "rc": rc})
            return rc
        _archive_models(step)

    print(f"\n=== SCORE_DEV {step} ===\n")
    import subprocess
    rc = subprocess.call(
        [sys.executable, str(ROOT / "scripts" / "score_dev_window.py"), "--config", str(overlay)],
        cwd=str(ROOT),
    )
    after = _read_public_p20()
    decision = "keep"
    reason = "ok"
    if after is None:
        decision, reason = "unknown", "no official_score_dev.json"
    elif after < KILL_ABS:
        decision, reason = "kill", f"P@20 {after:.4f} < {KILL_ABS}"
    elif step.startswith("FP_") and after < E0_P20 + KEEP_MARGIN_VS_E0:
        decision, reason = "kill", f"P@20 {after:.4f} worse than E0-1.5pp"
    _log(step, {
        "status": decision,
        "reason": reason,
        "p20_before": before,
        "p20_after": after,
        "recipe": {k: recipe[k] for k in recipe if k != "note"},
    })
    return 0 if decision != "kill" else 1


def promote_if_gate() -> int:
    p20 = _read_public_p20()
    if p20 is None or p20 < 0.60:
        _log("promote", {"status": "blocked", "p20": p20, "need": 0.60})
        print("Promote blocked: need official primary_score >= 0.60", file=sys.stderr)
        return 1
    import subprocess
    rc = subprocess.call(
        [sys.executable, str(ROOT / "scripts" / "ship_models.py"), "--config", "configs/real.yaml"],
        cwd=str(ROOT),
    )
    _log("promote", {"status": "shipped" if rc == 0 else "ship_failed", "p20": p20, "rc": rc})
    return rc


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--step", default=None, help="Recipe id, e.g. FP_inventory, CW_4, E2b_early")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--score-only", action="store_true", help="Skip pipeline (1A-style)")
    ap.add_argument("--promote-if-gate", action="store_true")
    args = ap.parse_args()
    if args.list:
        print(json.dumps(sorted(_recipes()), indent=2))
        return 0
    if args.promote_if_gate:
        return promote_if_gate()
    if not args.step:
        ap.error("Provide --step or --list or --promote-if-gate")
    return run_step(args.step, skip_pipeline=args.score_only)


if __name__ == "__main__":
    raise SystemExit(main())
