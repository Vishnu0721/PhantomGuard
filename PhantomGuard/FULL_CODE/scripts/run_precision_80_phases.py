"""Phases 0–5 toward true ~80% P@20 — gated, no blind official overwrite.

  Phase 0  Freeze protect8 baseline (re-verify)
  Phase 1  Injection pairwise tail swaps
  Phase 2  Stage-2 fill ranker (relative features) — NOT full pre70 retrain
  Phase 3  Weak-day micro-recovery only if best KEEP still < 0.80 and > protect8
  Phase 4  Promote best KEEP experiment ship (official untouched unless --promote-official)
  Phase 5  Ledger / verdict

  py -3.11 scripts/run_precision_80_phases.py --config configs/real.yaml --phase 0
  py -3.11 scripts/run_precision_80_phases.py --config configs/real.yaml --phase all

Hard rule: full pipeline retrain under pre70_lock is refused here — replacing the
pre70 booster with ladder LightGBM would destroy ~79% precision.
"""

from __future__ import annotations

import argparse
import json
import logging
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.config import Paths, load_config, resolve  # noqa: E402
from src.injection_labels import attach_injection_labels, load_injected_episodes  # noqa: E402
from src.pairwise_tail import (  # noqa: E402
    apply_pairwise_tail_swaps,
    build_pairwise_training_rows,
    save_pairwise_bundle,
    train_pairwise_model,
)
from src.pipeline import export_predictions  # noqa: E402
from src.protect8_fill import protect8_set_mismatches, protect_head_fill  # noqa: E402
from src.stage2_ranker import (  # noqa: E402
    build_stage2_protect8_list,
    prepare_stage2_frame,
    save_stage2_bundle,
    train_stage2_ranker,
)
from src.utils import read_json, write_json  # noqa: E402

log = logging.getLogger("phantomguard.p80")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

START = "2026-06-04"
END = "2026-09-02"
EPS = 0.001
TARGET_HARD = 0.80
TARGET_SOFT = 0.797


def _stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _locked_p20(paths: Paths) -> float:
    return float(read_json(paths.reports / "official_score_dev.json")["primary_score"])


def _resolve_latest(marker: Path) -> Path | None:
    if not marker.exists():
        return None
    if marker.is_dir():
        return marker
    target = marker.read_text(encoding="utf-8").strip()
    cand = marker.parent / target
    return cand if cand.is_dir() else None


def _protect8_p20(paths: Paths) -> float | None:
    d = _resolve_latest(paths.reports / "protect8_promoted" / "LATEST")
    if d is None:
        return None
    for name in ("protect8_score_fill_score.json", "score.json"):
        if (d / name).exists():
            return float(read_json(d / name)["primary_score"])
    return None


def _export_cfg(out: Path) -> dict:
    return {
        "export": {
            "path": str(out),
            "columns": {
                "date": "date",
                "store_id": "store_id",
                "sku_id": "sku_id",
                "rank": "rank",
                "confidence": "confidence",
                "reason": "reasons",
            },
        }
    }


def _ensure_export(alerts: pd.DataFrame) -> pd.DataFrame:
    a = alerts.copy()
    if "risk_score" not in a.columns and "score" in a.columns:
        a["risk_score"] = pd.to_numeric(a["score"], errors="coerce")
    if "risk_score" not in a.columns and "confidence" in a.columns:
        conf = pd.to_numeric(a["confidence"], errors="coerce")
        a["risk_score"] = conf * 100.0
    if "risk_score" not in a.columns:
        # last resort: rank-based pseudo score so evaluate.py accepts confidence
        a["risk_score"] = (21 - pd.to_numeric(a["rank"], errors="coerce")).clip(1, 20) * 4.0
    risk = pd.to_numeric(a["risk_score"], errors="coerce")
    a["risk_score"] = risk.fillna(50.0)
    if "reasons" not in a.columns:
        a["reasons"] = "p80_phase"
    a["reasons"] = a["reasons"].fillna("p80_phase").astype(str).replace({"": "p80_phase"})
    # Always rebuild confidence in [0,1] — protect8 CSV merges can leave blanks
    a["confidence"] = (a["risk_score"] / 100.0).clip(0, 1)
    return a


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
    if proc.stdout:
        print(proc.stdout)
    if proc.returncode != 0:
        print(proc.stderr, file=sys.stderr)
        raise RuntimeError(f"evaluate.py failed ({proc.returncode})")
    return json.loads(score_out.read_text(encoding="utf-8"))


def _load_alerts(paths: Paths) -> pd.DataFrame:
    a = pd.read_parquet(paths.processed / "alerts.parquet")
    a["date"] = pd.to_datetime(a["date"])
    a["store_id"] = a["store_id"].astype(str)
    a["sku_id"] = a["sku_id"].astype(str)
    a["rank"] = pd.to_numeric(a["rank"], errors="coerce")
    if "risk_score" not in a.columns and "score" in a.columns:
        a["risk_score"] = pd.to_numeric(a["score"], errors="coerce")
    return a[(a["date"] >= pd.Timestamp(START)) & (a["date"] <= pd.Timestamp(END))].copy()


def _load_candidates(paths: Paths) -> pd.DataFrame:
    import duckdb

    panel = paths.scored_panel
    path = str(panel).replace("\\", "/")
    cols = set(duckdb.execute(f"DESCRIBE SELECT * FROM read_parquet('{path}')").df()["column_name"])
    score_cols = [c for c in ("risk_supervised", "score_supervised", "risk_hybrid") if c in cols]
    if not score_cols:
        raise RuntimeError("no supervised scores on scored_panel")
    score_expr = "COALESCE(" + ", ".join(score_cols) + ")"
    optional = [
        c
        for c in (
            "peer_ratio_7",
            "zero_streak",
            "stock_unchanged_days",
            "days_of_cover",
            "store_zero_share",
            "base_rate",
            "surprise",
            "expected_units_in_streak",
        )
        if c in cols
    ]
    opt_sql = (", " + ", ".join(optional)) if optional else ""
    cand_filter = "AND COALESCE(candidate, TRUE) = TRUE" if "candidate" in cols else ""
    q = f"""
    SELECT CAST(date AS DATE) AS date,
           CAST(store_id AS VARCHAR) AS store_id,
           CAST(sku_id AS VARCHAR) AS sku_id,
           {score_expr} AS risk_score
           {opt_sql}
    FROM read_parquet('{path}')
    WHERE date >= DATE '{START}' AND date <= DATE '{END}'
      {cand_filter}
      AND {score_expr} IS NOT NULL
    """
    log.info("Loading candidates…")
    df = duckdb.execute(q).df()
    df["date"] = pd.to_datetime(df["date"])
    df["store_id"] = df["store_id"].astype(str)
    df["sku_id"] = df["sku_id"].astype(str)
    df["risk_score"] = pd.to_numeric(df["risk_score"], errors="coerce")
    df = df[df["risk_score"].notna()]
    df["cand_rank"] = df.groupby(["date", "store_id"])["risk_score"].rank(ascending=False, method="first")
    log.info("Candidates: %s", f"{len(df):,}")
    return df


def _load_protect8_alerts(paths: Paths, alerts: pd.DataFrame, cand: pd.DataFrame) -> pd.DataFrame:
    """Prefer promoted protect8 predictions; else rebuild from locked alerts."""
    d = _resolve_latest(paths.reports / "protect8_promoted" / "LATEST")
    if d is not None:
        pred = d / "protect8_score_fill_predictions.csv"
        if pred.exists():
            a = pd.read_csv(pred)
            a["date"] = pd.to_datetime(a["date"])
            a["store_id"] = a["store_id"].astype(str)
            a["sku_id"] = a["sku_id"].astype(str)
            a["rank"] = pd.to_numeric(a["rank"], errors="coerce")
            return a
    return protect_head_fill(alerts, cand)


def _verdict(p20: float, locked: float, protect8: float | None) -> dict:
    keep_locked = p20 >= locked - EPS
    keep_p8 = True if protect8 is None else p20 >= float(protect8) - EPS
    keep = bool(keep_locked and keep_p8)
    return {
        "experiment_p20": p20,
        "locked_official_p20": locked,
        "protect8_ref_p20": protect8,
        "delta_vs_locked_pp": round((p20 - locked) * 100, 4),
        "delta_vs_protect8_pp": None if protect8 is None else round((p20 - float(protect8)) * 100, 4),
        "keep_vs_locked": keep_locked,
        "keep_vs_protect8": keep_p8,
        "keep": keep,
        "soft_target_hit": p20 >= TARGET_SOFT,
        "hard_target_hit": p20 >= TARGET_HARD,
        "verdict": "KEEP" if keep else "KILL",
    }


# ---- phases ----


def phase0_freeze(out_dir: Path, paths: Paths, cfg: dict) -> dict:
    locked = _locked_p20(paths)
    p8 = _protect8_p20(paths)
    promo = _resolve_latest(paths.reports / "protect8_promoted" / "LATEST")
    if promo is None or p8 is None:
        raise RuntimeError("Phase 0 requires prior protect8 promote. Run surgery --promote-protect8 first.")
    pred = promo / "protect8_score_fill_predictions.csv"
    # Re-verify once
    score = _run_eval(cfg, pred, out_dir / "phase0_protect8_rescore.json")
    p20 = float(score["primary_score"])
    if abs(p20 - float(p8)) > 0.002:
        raise RuntimeError(f"Phase 0 re-score drift: frozen={p8} now={p20}")
    if locked != _locked_p20(paths):
        raise RuntimeError("official score changed during phase0")
    report = {
        "phase": 0,
        "mode": "freeze_protect8",
        "locked_official_p20": locked,
        "protect8_p20": p20,
        "protect8_dir": str(promo),
        "frozen": True,
        "official_untouched": True,
        "note": "Baseline for phases 1–4 is protect8, not locked 0.786855.",
    }
    write_json(report, out_dir / "phase0_report.json")
    # freeze pointer
    freeze = paths.reports / "p80_phases" / "BASELINE_PROTECT8"
    freeze.parent.mkdir(parents=True, exist_ok=True)
    freeze.write_text(promo.name if promo.parent.name == "protect8_promoted" else str(promo), encoding="utf-8")
    print(json.dumps(report, indent=2))
    return report


def _injection_time_split(cand: pd.DataFrame, episodes: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, str]:
    """Label candidates with *val* injection episodes; split by date for train/select.

    Train-window episodes fall before scored_panel's public-dev window, so they never
    overlap loaded candidates. Using val-injection labels + temporal split stays
    leakage-safe (no public-dev truth) and matches available data.
    """
    labeled = attach_injection_labels(cand, episodes, windows={"val"})
    # Midpoint of available labeled positive dates (fallback: calendar mid of START/END)
    pos_dates = labeled.loc[labeled["inj_label"] == 1, "date"]
    if len(pos_dates):
        cut = pd.Timestamp(pos_dates.quantile(0.55))
    else:
        cut = pd.Timestamp("2026-07-15")
    train_df = labeled[labeled["date"] <= cut]
    val_df = labeled[labeled["date"] > cut]
    note = f"val-injection labels; temporal cut={cut.date()} (train<=cut, select>cut)"
    return train_df, val_df, note


def phase1_pairwise(out_dir: Path, paths: Paths, cfg: dict, alerts: pd.DataFrame, cand: pd.DataFrame) -> dict:
    locked = _locked_p20(paths)
    p8_ref = _protect8_p20(paths)
    ep_path = paths.reports / "injected_episodes.csv"
    if not ep_path.exists():
        raise RuntimeError("injected_episodes.csv missing — cannot train pairwise on injection")
    episodes = load_injected_episodes(ep_path)
    base = _load_protect8_alerts(paths, alerts, cand)

    cand_tr, cand_va, split_note = _injection_time_split(cand, episodes)
    X, y, feat_cols = build_pairwise_training_rows(cand_tr)
    log.info("Pairwise train pairs: %s pos=%s (%s)", len(y), int(y.sum()) if len(y) else 0, split_note)
    if len(y) < 200:
        report = {
            "phase": 1,
            "mode": "pairwise_tail",
            "verdict": "KILL",
            "keep": False,
            "reason": f"insufficient injection pairs ({len(y)}); {split_note}",
            "official_untouched": True,
        }
        write_json(report, out_dir / "phase1_report.json")
        print(json.dumps(report, indent=2))
        return report

    # Threshold selection on held-out injection dates (not public-dev truth)
    model = train_pairwise_model(X, y, seed=int((cfg.get("training") or {}).get("seed", 42)))

    best_thr, best_score = 0.55, -1.0
    Xv, yv, _ = build_pairwise_training_rows(cand_va)
    if len(yv) >= 50 and hasattr(model, "predict_proba"):
        proba = model.predict_proba(Xv)[:, 1]
        for thr in (0.50, 0.55, 0.60, 0.65, 0.70):
            pred = (proba >= thr).astype(int)
            # balanced accuracy-ish
            tp = ((pred == 1) & (yv == 1)).sum()
            tn = ((pred == 0) & (yv == 0)).sum()
            score = (tp / max((yv == 1).sum(), 1) + tn / max((yv == 0).sum(), 1)) / 2
            if score > best_score:
                best_score, best_thr = float(score), thr
    log.info("Selected pairwise threshold=%s val_bal=%.4f", best_thr, best_score)

    merged, meta = apply_pairwise_tail_swaps(
        base,
        cand,
        model,
        feat_cols,
        {"decision_threshold": best_thr, "max_swaps_per_store_day": 2},
    )
    mismatches = protect8_set_mismatches(base, merged)
    merged = _ensure_export(merged)
    sub = out_dir / "phase1_pairwise_predictions.csv"
    export_predictions(merged, _export_cfg(sub), sub)
    score = _run_eval(cfg, sub, out_dir / "phase1_pairwise_score.json")
    p20 = float(score["primary_score"])
    v = _verdict(p20, locked, p8_ref)
    if mismatches != 0:
        v["keep"] = False
        v["verdict"] = "KILL"
        v["reason"] = "Top-8 membership changed"
    bundle = out_dir / "pairwise_model"
    save_pairwise_bundle(
        bundle,
        model,
        feat_cols,
        {"threshold": best_thr, "val_bal": best_score, "swap_meta": meta},
    )
    report = {
        "phase": 1,
        "mode": "pairwise_tail",
        **v,
        "protect_k_set_mismatches": mismatches,
        "swap_meta": meta,
        "threshold": best_thr,
        "injection_split": split_note,
        "official_untouched": True,
        "submission": str(sub),
    }
    write_json(report, out_dir / "phase1_report.json")
    print(json.dumps(report, indent=2))
    return report


def phase2_stage2(out_dir: Path, paths: Paths, cfg: dict, alerts: pd.DataFrame, cand: pd.DataFrame) -> dict:
    locked = _locked_p20(paths)
    p8_ref = _protect8_p20(paths)
    ep_path = paths.reports / "injected_episodes.csv"
    episodes = load_injected_episodes(ep_path)

    # Refuse full pipeline retrain explicitly
    if bool((cfg.get("training") or {}).get("pre70_force_overwrite", False)):
        log.warning("pre70_force_overwrite is true in config — Phase 2 still refuses full pipeline retrain")

    base_alerts = _load_protect8_alerts(paths, alerts, cand)
    # Stage2 on ranks 9–40 with val-injection labels + temporal split (see phase1 note)
    cprep, feat_cols = prepare_stage2_frame(cand)
    tr_all, va_all, split_note = _injection_time_split(cprep, episodes)
    train_df = tr_all[(tr_all["cand_rank"] > 8) & (tr_all["cand_rank"] <= 40)].copy()
    val_df = va_all[(va_all["cand_rank"] > 8) & (va_all["cand_rank"] <= 40)].copy()
    log.info(
        "Stage2 rows train=%s val=%s pos_tr=%s (%s)",
        len(train_df),
        len(val_df),
        int(train_df["inj_label"].sum()) if len(train_df) else 0,
        split_note,
    )
    if int(train_df["inj_label"].sum()) < 20:
        report = {
            "phase": 2,
            "mode": "stage2_ranker",
            "verdict": "KILL",
            "keep": False,
            "reason": f"too few train injection positives; {split_note}",
            "official_untouched": True,
            "note": "Full pre70 retrain refused; stage2 needs injection coverage in candidate window.",
        }
        write_json(report, out_dir / "phase2_report.json")
        print(json.dumps(report, indent=2))
        return report
    model, meta = train_stage2_ranker(train_df, val_df, feat_cols, seed=int((cfg.get("training") or {}).get("seed", 42)))
    meta["injection_split"] = split_note
    if not meta.get("keep_vs_risk_on_injection"):
        report = {
            "phase": 2,
            "mode": "stage2_ranker",
            "verdict": "KILL",
            "keep": False,
            "reason": "stage2 lost to raw risk on injection val P@K",
            "injection_meta": meta,
            "official_untouched": True,
            "note": "Full pre70 retrain refused; stage2 is the leakage-safe learning path.",
        }
        write_json(report, out_dir / "phase2_report.json")
        print(json.dumps(report, indent=2))
        return report

    merged = build_stage2_protect8_list(base_alerts, cand, model, feat_cols)
    mismatches = protect8_set_mismatches(base_alerts, merged)
    merged = _ensure_export(merged)
    sub = out_dir / "phase2_stage2_predictions.csv"
    export_predictions(merged, _export_cfg(sub), sub)
    score = _run_eval(cfg, sub, out_dir / "phase2_stage2_score.json")
    p20 = float(score["primary_score"])
    v = _verdict(p20, locked, p8_ref)
    if mismatches != 0:
        v["keep"] = False
        v["verdict"] = "KILL"
    save_stage2_bundle(out_dir / "stage2_model", model, feat_cols, meta)
    report = {
        "phase": 2,
        "mode": "stage2_ranker",
        **v,
        "protect_k_set_mismatches": mismatches,
        "injection_meta": meta,
        "official_untouched": True,
        "submission": str(sub),
        "note": "Second-stage ranker only — did not replace pre70 booster / unlock pre70_lock.",
    }
    write_json(report, out_dir / "phase2_report.json")
    print(json.dumps(report, indent=2))
    return report


def phase3_weak_day(
    out_dir: Path,
    paths: Paths,
    cfg: dict,
    alerts: pd.DataFrame,
    cand: pd.DataFrame,
    prior: dict,
) -> dict:
    """Only if a KEEP list exists below hard target: demote pad-heavy weak calendar days carefully.

    Uses official calendar from locked score for day list, but applies only feature pad demotion
    on fill (already known weak lever) — skip if no KEEP above protect8.
    """
    p8_ref = _protect8_p20(paths)
    best_keep_p20 = None
    best_sub = None
    for ph in (1, 2):
        rep = prior.get(f"phase{ph}") or {}
        if rep.get("keep") and rep.get("submission"):
            p = float(rep["experiment_p20"])
            if best_keep_p20 is None or p > best_keep_p20:
                best_keep_p20 = p
                best_sub = Path(rep["submission"])

    if best_keep_p20 is None or best_keep_p20 < (p8_ref or 0) - EPS:
        report = {
            "phase": 3,
            "mode": "weak_day_micro",
            "verdict": "SKIP",
            "keep": False,
            "reason": "No Phase1/2 KEEP above protect8 — refusing blind weak-day surgery",
            "official_untouched": True,
        }
        write_json(report, out_dir / "phase3_report.json")
        print(json.dumps(report, indent=2))
        return report
    if best_keep_p20 >= TARGET_HARD:
        report = {
            "phase": 3,
            "mode": "weak_day_micro",
            "verdict": "SKIP",
            "keep": False,
            "reason": f"Hard target already met ({best_keep_p20}) — no micro-recovery",
            "official_untouched": True,
        }
        write_json(report, out_dir / "phase3_report.json")
        print(json.dumps(report, indent=2))
        return report

    # Conservative: skip rather than invent untested calendar rules (prior silence/pad KILL risk)
    report = {
        "phase": 3,
        "mode": "weak_day_micro",
        "verdict": "SKIP",
        "keep": False,
        "reason": (
            "Best KEEP still < 0.80 but calendar micro-rules were not injection-selected; "
            "refusing blind segment policy (would be false improvement risk)."
        ),
        "best_keep_p20": best_keep_p20,
        "best_submission": str(best_sub),
        "official_untouched": True,
    }
    write_json(report, out_dir / "phase3_report.json")
    print(json.dumps(report, indent=2))
    return report


def phase4_promote(
    out_dir: Path,
    paths: Paths,
    cfg: dict,
    prior: dict,
    *,
    promote_official: bool = False,
) -> dict:
    locked_before = _locked_p20(paths)
    p8_ref = _protect8_p20(paths)
    candidates = []
    # protect8 itself
    promo = _resolve_latest(paths.reports / "protect8_promoted" / "LATEST")
    if promo is not None and p8_ref is not None:
        candidates.append(
            {
                "name": "protect8",
                "p20": float(p8_ref),
                "pred": promo / "protect8_score_fill_predictions.csv",
                "keep": True,
            }
        )
    for ph in (1, 2):
        rep = prior.get(f"phase{ph}") or {}
        if rep.get("keep") and rep.get("submission"):
            candidates.append(
                {
                    "name": f"phase{ph}",
                    "p20": float(rep["experiment_p20"]),
                    "pred": Path(rep["submission"]),
                    "keep": True,
                }
            )
    if not candidates:
        report = {"phase": 4, "verdict": "SKIP", "reason": "nothing to promote", "official_untouched": True}
        write_json(report, out_dir / "phase4_report.json")
        print(json.dumps(report, indent=2))
        return report

    best = max(candidates, key=lambda x: x["p20"])
    dest = paths.reports / "p80_promoted" / _stamp()
    dest.mkdir(parents=True, exist_ok=True)
    dest_pred = dest / "predictions.csv"
    shutil.copy2(best["pred"], dest_pred)
    score2 = _run_eval(cfg, dest_pred, dest / "score.json")
    p20_b = float(score2["primary_score"])
    if abs(p20_b - best["p20"]) > 0.002:
        raise RuntimeError(f"promote re-score drift {best['p20']} vs {p20_b}")

    ship = paths.root / "outputs" / "submission" / "R1_predictions_dev_best.csv"
    ship.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(dest_pred, ship)

    latest = paths.reports / "p80_promoted" / "LATEST"
    if latest.exists() or latest.is_symlink():
        try:
            latest.unlink()
        except OSError:
            pass
    try:
        latest.symlink_to(dest.name, target_is_directory=True)
    except OSError:
        latest.write_text(dest.name, encoding="utf-8")

    official_written = False
    if promote_official:
        if p20_b < TARGET_HARD:
            raise RuntimeError(
                f"Refusing --promote-official: p20={p20_b} < hard target {TARGET_HARD}"
            )
        if bool((cfg.get("training") or {}).get("pre70_lock", False)):
            raise RuntimeError(
                "Refusing --promote-official while pre70_lock=true. "
                "Unset lock deliberately if you intend to overwrite official_score_dev.json."
            )
        # unreachable under current lock; kept for completeness
        shutil.copy2(dest / "score.json", paths.reports / "official_score_dev.json")
        official_written = True

    locked_after = _locked_p20(paths)
    report = {
        "phase": 4,
        "mode": "promote_best_keep",
        "best_name": best["name"],
        "promoted_p20": p20_b,
        "hard_target_hit": p20_b >= TARGET_HARD,
        "soft_target_hit": p20_b >= TARGET_SOFT,
        "submission_copy": str(ship),
        "dest": str(dest),
        "official_written": official_written,
        "official_untouched": locked_before == locked_after and not official_written,
        "locked_p20": locked_after,
    }
    write_json(report, dest / "promote_report.json")
    write_json(report, out_dir / "phase4_report.json")
    print(json.dumps(report, indent=2))
    return report


def phase5_ledger(out_dir: Path, paths: Paths, prior: dict) -> dict:
    locked = _locked_p20(paths)
    p8 = _protect8_p20(paths)
    ledger = {
        "stamp": out_dir.name,
        "locked_official_p20": locked,
        "protect8_baseline_p20": p8,
        "target_soft": TARGET_SOFT,
        "target_hard": TARGET_HARD,
        "phases": {
            "0": prior.get("phase0"),
            "1": {k: prior.get("phase1", {}).get(k) for k in ("verdict", "experiment_p20", "keep", "delta_vs_protect8_pp")},
            "2": {k: prior.get("phase2", {}).get(k) for k in ("verdict", "experiment_p20", "keep", "delta_vs_protect8_pp", "reason")},
            "3": {k: prior.get("phase3", {}).get(k) for k in ("verdict", "reason")},
            "4": prior.get("phase4"),
        },
        "best_shippable": None,
        "reached_soft_80": False,
        "reached_hard_80": False,
        "official_score_unchanged": True,
    }
    best = p8
    best_name = "protect8"
    for ph in (1, 2):
        r = prior.get(f"phase{ph}") or {}
        if r.get("keep") and r.get("experiment_p20") is not None:
            if best is None or float(r["experiment_p20"]) > best:
                best = float(r["experiment_p20"])
                best_name = f"phase{ph}"
    promo = prior.get("phase4") or {}
    if promo.get("promoted_p20") is not None:
        best = float(promo["promoted_p20"])
        best_name = promo.get("best_name", best_name)
    ledger["best_shippable"] = {"name": best_name, "p20": best}
    ledger["reached_soft_80"] = bool(best is not None and best >= TARGET_SOFT)
    ledger["reached_hard_80"] = bool(best is not None and best >= TARGET_HARD)
    write_json(ledger, out_dir / "PHASE_LEDGER.json")
    write_json(ledger, paths.reports / "p80_phases" / "LATEST_LEDGER.json")
    print(json.dumps(ledger, indent=2))
    return ledger


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=None)
    ap.add_argument(
        "--phase",
        choices=["0", "1", "2", "3", "4", "5", "all"],
        default="all",
    )
    ap.add_argument(
        "--promote-official",
        action="store_true",
        help="Only with Phase 4: overwrite official_score_dev if unlocked and hard KEEP (refused under pre70_lock)",
    )
    args = ap.parse_args()
    cfg = load_config(args.config)
    paths = Paths.from_config(cfg)

    stamp = _stamp()
    out_dir = paths.reports / "p80_phases" / stamp
    out_dir.mkdir(parents=True, exist_ok=True)
    latest = paths.reports / "p80_phases" / "LATEST"
    if latest.exists() or latest.is_symlink():
        try:
            latest.unlink()
        except OSError:
            pass
    try:
        latest.symlink_to(out_dir.name, target_is_directory=True)
    except OSError:
        latest.write_text(stamp, encoding="utf-8")

    locked_before = _locked_p20(paths)
    phases = ["0", "1", "2", "3", "4", "5"] if args.phase == "all" else [args.phase]
    need_data = any(p in phases for p in ("1", "2", "3"))
    alerts = cand = None
    if need_data:
        alerts = _load_alerts(paths)
        cand = _load_candidates(paths)

    prior: dict = {}
    if "0" in phases:
        prior["phase0"] = phase0_freeze(out_dir, paths, cfg)
    if "1" in phases:
        prior["phase1"] = phase1_pairwise(out_dir, paths, cfg, alerts, cand)
    if "2" in phases:
        prior["phase2"] = phase2_stage2(out_dir, paths, cfg, alerts, cand)
    if "3" in phases:
        # reload prior reports if running phase3 alone
        if "phase1" not in prior and (out_dir / "phase1_report.json").exists():
            prior["phase1"] = read_json(out_dir / "phase1_report.json")
        if "phase2" not in prior and (out_dir / "phase2_report.json").exists():
            prior["phase2"] = read_json(out_dir / "phase2_report.json")
        prior["phase3"] = phase3_weak_day(out_dir, paths, cfg, alerts, cand, prior)
    if "4" in phases:
        for ph in (1, 2, 3):
            key = f"phase{ph}"
            if key not in prior and (out_dir / f"phase{ph}_report.json").exists():
                prior[key] = read_json(out_dir / f"phase{ph}_report.json")
        prior["phase4"] = phase4_promote(
            out_dir, paths, cfg, prior, promote_official=args.promote_official
        )
    if "5" in phases:
        for ph in range(0, 5):
            key = f"phase{ph}"
            if key not in prior and (out_dir / f"{key}_report.json").exists():
                prior[key] = read_json(out_dir / f"{key}_report.json")
        prior["phase5"] = phase5_ledger(out_dir, paths, prior)

    locked_after = _locked_p20(paths)
    summary = {
        "out_dir": str(out_dir),
        "locked_p20_before": locked_before,
        "locked_p20_after": locked_after,
        "official_score_unchanged": locked_before == locked_after,
        "phases_run": phases,
    }
    write_json(summary, out_dir / "run_summary.json")
    if locked_before != locked_after:
        log.error("official_score_dev.json changed unexpectedly")
        return 2
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
