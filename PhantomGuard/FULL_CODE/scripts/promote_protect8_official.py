"""Promote KEEP protect8 fill into official public-dev score artifacts.

Gates:
  - protect8_promoted LATEST must exist
  - re-score must match frozen protect8 P@20 (±0.002)
  - Top-8 membership vs locked alerts must still pass
  - Does NOT unlock pre70_lock / does NOT retrain / does NOT replace shipped models

Writes:
  - reports/official_score_dev.json (+ full bundle extras)
  - docs/public_dev_score.json snapshot
  - outputs/submission/R1_predictions_dev.csv
  - data/processed/alerts_protect8 overlay note; optional --update-alerts

  py -3.11 scripts/promote_protect8_official.py --config configs/real.yaml
  py -3.11 scripts/promote_protect8_official.py --config configs/real.yaml --update-alerts
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.config import Paths, load_config, resolve  # noqa: E402
from src.evaluation import precision_at_rank_cutoffs  # noqa: E402
from src.protect8_fill import protect8_set_mismatches  # noqa: E402
from src.utils import read_json, write_json  # noqa: E402

EPS = 0.002


def _resolve_latest(marker: Path) -> Path:
    if not marker.exists():
        raise FileNotFoundError(marker)
    if marker.is_dir():
        return marker
    target = marker.read_text(encoding="utf-8").strip()
    cand = marker.parent / target
    if not cand.is_dir():
        raise FileNotFoundError(cand)
    return cand


def _run_eval(cfg: dict, submission: Path, score_out: Path) -> dict:
    truth = resolve(Path(cfg["dataset"]["base_dir"]) / "dev_truth.csv")
    evaluator = resolve(cfg["evaluation"]["official_evaluator_path"])
    score_out.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        sys.executable,
        str(evaluator),
        "--submission",
        str(submission),
        "--truth",
        str(truth),
        "--out",
        str(score_out),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, cwd=str(evaluator.parent))
    print(proc.stdout)
    if proc.returncode != 0:
        print(proc.stderr, file=sys.stderr)
        raise RuntimeError(f"evaluate.py failed ({proc.returncode})")
    return json.loads(score_out.read_text(encoding="utf-8"))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=None)
    ap.add_argument(
        "--update-alerts",
        action="store_true",
        help="Replace scored-window Top-20 rows in alerts.parquet with protect8 list (joined attrs)",
    )
    args = ap.parse_args()
    cfg = load_config(args.config)
    paths = Paths.from_config(cfg)

    promo = _resolve_latest(paths.reports / "protect8_promoted" / "LATEST")
    pred = promo / "protect8_score_fill_predictions.csv"
    frozen_score = read_json(promo / "protect8_score_fill_score.json")
    frozen_p20 = float(frozen_score["primary_score"])
    if abs(frozen_p20 - 0.792054) > 0.01 and frozen_p20 < 0.79:
        raise RuntimeError(f"Protect8 frozen score looks wrong: {frozen_p20}")

    # Backup prior official
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    bak_dir = paths.reports / "official_pre_protect8_promote" / stamp
    bak_dir.mkdir(parents=True, exist_ok=True)
    for name in ("official_score_dev.json", "official_score_dev_full.json"):
        src = paths.reports / name
        if src.exists():
            shutil.copy2(src, bak_dir / name)
    old_p20 = float(read_json(bak_dir / "official_score_dev.json")["primary_score"]) if (bak_dir / "official_score_dev.json").exists() else None

    # Membership gate vs locked alerts head
    alerts = pd.read_parquet(paths.processed / "alerts.parquet")
    alerts["date"] = pd.to_datetime(alerts["date"])
    alerts["store_id"] = alerts["store_id"].astype(str)
    alerts["sku_id"] = alerts["sku_id"].astype(str)
    alerts["rank"] = pd.to_numeric(alerts["rank"], errors="coerce")
    start, end = pd.Timestamp("2026-06-04"), pd.Timestamp("2026-09-02")
    alerts_w = alerts[(alerts["date"] >= start) & (alerts["date"] <= end)].copy()

    merged = pd.read_csv(pred)
    merged["date"] = pd.to_datetime(merged["date"])
    merged["store_id"] = merged["store_id"].astype(str)
    merged["sku_id"] = merged["sku_id"].astype(str)
    merged["rank"] = pd.to_numeric(merged["rank"], errors="coerce")
    mismatches = protect8_set_mismatches(alerts_w, merged, protect_k=8)
    if mismatches != 0:
        raise RuntimeError(f"Top-8 membership gate failed: {mismatches} store-days")

    # Re-score into staging then promote
    stage = paths.reports / "protect8_official_promote" / stamp
    stage.mkdir(parents=True, exist_ok=True)
    stage_pred = stage / "predictions.csv"
    shutil.copy2(pred, stage_pred)
    score = _run_eval(cfg, stage_pred, stage / "score.json")
    p20 = float(score["primary_score"])
    if abs(p20 - frozen_p20) > EPS:
        raise RuntimeError(f"Re-score drift: frozen={frozen_p20} now={p20}")
    if p20 + 1e-9 < float(old_p20 or 0) - 0.001:
        raise RuntimeError(f"Refusing promote: new {p20} < previous official {old_p20}")

    # Shortlist diagnostics on the promoted list
    truth = pd.read_csv(resolve(Path(cfg["dataset"]["base_dir"]) / "dev_truth.csv"))
    truth["date"] = pd.to_datetime(truth["date"])
    for c in ("store_id", "sku_id"):
        truth[c] = truth[c].astype(str)
    if "label_type" in truth.columns:
        truth = truth[truth["label_type"].astype(str).isin(["phantom", "misplaced"])]
    truth = truth[["date", "store_id", "sku_id"]].drop_duplicates()
    shortlist = precision_at_rank_cutoffs(merged, truth, cutoffs=(5, 8, 20))

    # Write official score
    write_json(score, paths.reports / "official_score_dev.json")
    full = {
        **score,
        "extras": {
            "experiment_id": "protect8_score_fill_official_promote",
            "promoted_from": str(promo),
            "previous_official_p20": old_p20,
            "promote_stamp": stamp,
            "shortlist_precision": shortlist,
            "leakage_protocol": (
                "Protect8 is score-only list surgery on locked pre-70 supervised scores. "
                "Top-8 frozen from prior official alerts; ranks 9–20 refilled by supervised score. "
                "No model retrain; pre70_lock remains true."
            ),
            "baseline_dev_p20_approx": 0.4,
            "e0_dev_p20_approx": 0.433,
            "protect8_promote": True,
        },
    }
    write_json(full, paths.reports / "official_score_dev_full.json")

    # Snapshot for Model Evaluation fallback
    snap = {
        "source": "official evaluate.py after protect8 score-fill promote",
        "window": {"start": "2026-06-04", "end": "2026-09-02"},
        "baseline_dev_p20_approx": 0.4,
        "e0_dev_p20_approx": 0.433,
        "primary_score": p20,
        "ceiling_precision_at_20": score.get("ceiling_precision_at_20"),
        "primary_score_as_share_of_ceiling": score.get("primary_score_as_share_of_ceiling"),
        "row_recall": score.get("row_recall"),
        "episode_recall": score.get("episode_recall"),
        "n_hits": score.get("n_hits"),
        "n_positive_rows_in_truth": score.get("n_positive_rows_in_truth"),
        "n_positive_episodes_in_truth": score.get("n_positive_episodes_in_truth"),
        "share_of_flags_on_delisted_decoys": score.get("share_of_flags_on_delisted_decoys"),
        "n_store_days_scored": score.get("n_store_days_scored"),
        "n_store_days_missing": score.get("n_store_days_missing"),
        "shortlist_precision": shortlist,
        "experiment_id": "protect8_score_fill_official_promote",
        "previous_official_p20": old_p20,
        "note": "Official public-dev after gated protect8 promote. pre70_lock still true (no retrain).",
    }
    write_json(snap, ROOT / "docs" / "public_dev_score.json")

    # Official dev submission CSV
    ship = paths.root / "outputs" / "submission" / "R1_predictions_dev.csv"
    ship.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(stage_pred, ship)
    shutil.copy2(stage_pred, paths.root / "outputs" / "submission" / "R1_predictions_dev_protect8.csv")
    shutil.copy2(stage_pred, paths.root / "outputs" / "submission" / "R1_predictions_dev_best.csv")

    alerts_updated = False
    if args.update_alerts:
        # Replace window Top-20 with protect8 rows; keep out-of-window alerts
        other = alerts[~((alerts["date"] >= start) & (alerts["date"] <= end))].copy()
        # Join attributes from old alerts / panel where possible
        key_cols = ["date", "store_id", "sku_id"]
        attr = alerts_w.drop(columns=[c for c in ("rank",) if c in alerts_w.columns], errors="ignore")
        # prefer first attr row per key
        attr = attr.drop_duplicates(key_cols, keep="first")
        new_w = merged.merge(attr, on=key_cols, how="left", suffixes=("", "_old"))
        new_w["list_source"] = "protect8_official"
        if "reasons" not in new_w.columns:
            new_w["reasons"] = "protect8_score_fill"
        new_w["reasons"] = (
            new_w["reasons"].fillna("protect8_score_fill").astype(str).replace({"": "protect8_score_fill", "nan": "protect8_score_fill"})
        )
        # Ensure risk_score + confidence in [0,1] for dashboard / re-export reliability
        if "risk_score" not in new_w.columns and "confidence" in new_w.columns:
            new_w["risk_score"] = pd.to_numeric(new_w["confidence"], errors="coerce") * 100.0
        risk = pd.to_numeric(new_w.get("risk_score"), errors="coerce")
        conf = pd.to_numeric(new_w.get("confidence"), errors="coerce") if "confidence" in new_w.columns else None
        if conf is not None:
            risk = risk.fillna(conf * 100.0)
        risk = risk.fillna((21 - pd.to_numeric(new_w["rank"], errors="coerce")).clip(1, 20) * 4.0)
        new_w["risk_score"] = risk
        new_w["confidence"] = (risk / 100.0).clip(0, 1)
        out_alerts = pd.concat([other, new_w], ignore_index=True, sort=False)
        # backup
        shutil.copy2(paths.processed / "alerts.parquet", bak_dir / "alerts.parquet")
        out_alerts.to_parquet(paths.processed / "alerts.parquet", index=False)
        alerts_updated = True

    report = {
        "promoted_at": datetime.now(timezone.utc).isoformat(),
        "previous_official_p20": old_p20,
        "new_official_p20": p20,
        "delta_pp": None if old_p20 is None else round((p20 - float(old_p20)) * 100, 4),
        "protect8_dir": str(promo),
        "backup_dir": str(bak_dir),
        "top8_mismatches": mismatches,
        "shortlist_precision": shortlist,
        "submission": str(ship),
        "alerts_updated": alerts_updated,
        "pre70_lock_still_true": bool((cfg.get("training") or {}).get("pre70_lock", False)),
        "models_shipped_untouched": True,
    }
    write_json(report, stage / "promote_official_report.json")
    write_json(report, paths.reports / "protect8_official_promote" / "LATEST_REPORT.json")
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
