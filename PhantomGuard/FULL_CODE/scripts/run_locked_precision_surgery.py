"""Locked pre-70 precision surgery — experiment artifacts only.

Does NOT overwrite official_score_dev.json, models/shipped, or unlock pre70_lock
unless you pass an explicit promote flag AND KEEP gates pass.

  py -3.11 scripts/run_locked_precision_surgery.py --config configs/real.yaml --mode protect8_score_fill
  py -3.11 scripts/run_locked_precision_surgery.py --config configs/real.yaml --mode relative_fill
  py -3.11 scripts/run_locked_precision_surgery.py --config configs/real.yaml --mode conditioned_short_zero
  py -3.11 scripts/run_locked_precision_surgery.py --config configs/real.yaml --mode feature_tail_swap
  py -3.11 scripts/run_locked_precision_surgery.py --config configs/real.yaml --promote-protect8

Order for gated improvements: protect8 → relative_fill → conditioned_short_zero → feature_tail_swap.
Each mode is KEEP only if P@20 ≥ locked − ε and (for protect8 family) Top-8 sets unchanged.
Relative / conditioned / swap KEEP also require ≥ protect8 experiment P@20 when that score exists.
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
from src.error_analysis import build_fp_analysis, reason_breakdown  # noqa: E402
from src.pipeline import export_predictions  # noqa: E402
from src.protect8_fill import (  # noqa: E402
    PROTECT_K,
    TOP_K,
    protect8_set_mismatches,
    protect_head_fill,
)
from src.relative_features import apply_relative_fill_scores  # noqa: E402
from src.silence_gate import DEFAULTS as SILENCE_DEFAULTS  # noqa: E402
from src.silence_gate import build_silence_aware_top_k  # noqa: E402
from src.tail_swap import feature_limited_tail_swap  # noqa: E402
from src.utils import read_json, write_json  # noqa: E402

log = logging.getLogger("phantomguard.pre70_surgery")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

START = "2026-06-04"
END = "2026-09-02"
EPS = 0.001  # KEEP if experiment_p20 >= locked - EPS


def _stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _truth_pos(truth: pd.DataFrame) -> set[tuple]:
    t = truth.copy()
    t["date"] = pd.to_datetime(t["date"])
    t["store_id"] = t["store_id"].astype(str)
    t["sku_id"] = t["sku_id"].astype(str)
    if "label_type" in t.columns:
        t = t[t["label_type"].astype(str).isin(["phantom", "misplaced"])]
    return set(zip(t["date"], t["store_id"], t["sku_id"], strict=False))


def _load_truth(cfg: dict) -> pd.DataFrame:
    path = resolve(Path(cfg["dataset"]["base_dir"]) / "dev_truth.csv")
    return pd.read_csv(path)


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
    """Store-day candidates with scores for ranks beyond Top-20 (DuckDB; read-only)."""
    panel = paths.scored_panel
    if not panel.exists():
        log.warning("scored_panel missing — missed-TP / fill experiments limited")
        return pd.DataFrame()
    try:
        import duckdb
    except ImportError as exc:
        raise RuntimeError("duckdb required for candidate load") from exc
    path = str(panel).replace("\\", "/")
    cols = set(duckdb.execute(f"DESCRIBE SELECT * FROM read_parquet('{path}')").df()["column_name"].tolist())
    score_cols = [c for c in ("risk_supervised", "score_supervised", "risk_hybrid", "score_hybrid") if c in cols]
    if not score_cols:
        raise RuntimeError("No supervised/hybrid score columns on scored_panel")
    score_expr = "COALESCE(" + ", ".join(score_cols) + ")"
    optional = [
        c
        for c in (
            "peer_ratio_7",
            "zero_streak",
            "stock_unchanged_days",
            "days_of_cover",
            "velocity_band",
            "receipt_before_streak",
            "store_zero_share",
            "base_rate",
            "surprise",
            "expected_units_in_streak",
            "list_tier",
        )
        if c in cols
    ]
    opt_sql = (", " + ", ".join(optional)) if optional else ""
    cand_filter = "AND COALESCE(candidate, TRUE) = TRUE" if "candidate" in cols else ""
    q = f"""
    SELECT
      CAST(date AS DATE) AS date,
      CAST(store_id AS VARCHAR) AS store_id,
      CAST(sku_id AS VARCHAR) AS sku_id,
      {score_expr} AS risk_score
      {opt_sql}
    FROM read_parquet('{path}')
    WHERE date >= DATE '{START}' AND date <= DATE '{END}'
      {cand_filter}
      AND {score_expr} IS NOT NULL
    """
    log.info("Loading candidates from scored_panel via DuckDB…")
    df = duckdb.execute(q).df()
    df["date"] = pd.to_datetime(df["date"])
    df["store_id"] = df["store_id"].astype(str)
    df["sku_id"] = df["sku_id"].astype(str)
    df["risk_score"] = pd.to_numeric(df["risk_score"], errors="coerce")
    df = df[df["risk_score"].notna()]
    df["rank"] = df.groupby(["date", "store_id"])["risk_score"].rank(ascending=False, method="first")
    log.info("Candidates: %s rows", f"{len(df):,}")
    return df


def _run_evaluator(cfg: dict, submission: Path, score_out: Path) -> dict:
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
    log.info("evaluate.py → %s", score_out.name)
    proc = subprocess.run(cmd, capture_output=True, text=True, cwd=str(evaluator.parent))
    if proc.stdout:
        print(proc.stdout)
    if proc.stderr:
        print(proc.stderr, file=sys.stderr)
    if proc.returncode != 0:
        raise RuntimeError(f"evaluate.py failed ({proc.returncode})")
    return json.loads(score_out.read_text(encoding="utf-8"))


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
        },
    }


def _ensure_export_cols(alerts: pd.DataFrame) -> pd.DataFrame:
    a = alerts.copy()
    if "risk_score" not in a.columns and "score" in a.columns:
        a["risk_score"] = pd.to_numeric(a["score"], errors="coerce")
    if "reasons" not in a.columns:
        a["reasons"] = "pre70_surgery"
    if "confidence" not in a.columns:
        a["confidence"] = (pd.to_numeric(a["risk_score"], errors="coerce") / 100.0).clip(0, 1)
    return a


def _locked_baseline_p20(paths: Paths) -> float | None:
    p = paths.reports / "official_score_dev.json"
    if not p.exists():
        return None
    return float(read_json(p).get("primary_score"))


def _resolve_latest_dir(marker: Path) -> Path | None:
    """LATEST may be a symlink dir or a text file pointing at a sibling stamp folder."""
    if not marker.exists():
        return None
    if marker.is_dir():
        return marker
    if marker.is_file():
        target = marker.read_text(encoding="utf-8").strip()
        if not target:
            return None
        cand = marker.parent / target
        return cand if cand.is_dir() else None
    return None


def _protect8_ref_p20(paths: Paths) -> float | None:
    """Best known protect8 experiment score under reports/protect8_promoted or prior surgery."""
    promo_dir = _resolve_latest_dir(paths.reports / "protect8_promoted" / "LATEST")
    if promo_dir is not None:
        for name in ("protect8_score_fill_score.json", "score.json"):
            sc = promo_dir / name
            if sc.exists():
                return float(read_json(sc).get("primary_score"))
        rep = promo_dir / "protect8_score_fill_report.json"
        if rep.exists():
            return float(read_json(rep).get("experiment_p20") or read_json(rep).get("rescore_p20") or 0) or None
    surgery_dir = _resolve_latest_dir(paths.reports / "pre70_surgery" / "LATEST")
    if surgery_dir is not None:
        sc = surgery_dir / "protect8_score_fill_score.json"
        if sc.exists():
            return float(read_json(sc).get("primary_score"))
    return None


def _keep_vs_locked(p20: float, locked: float | None, *, mismatches: int = 0) -> bool:
    if locked is None:
        return False
    if mismatches != 0:
        return False
    return p20 >= float(locked) - EPS


def _keep_vs_protect8(p20: float, protect8: float | None) -> bool | None:
    """None = no protect8 reference yet; True/False = beat-or-tie protect8."""
    if protect8 is None:
        return None
    return p20 >= float(protect8) - EPS


def _soft_fp_mult(df: pd.DataFrame) -> pd.DataFrame:
    from src.fp_demote import apply_fp_demote

    cfg = {
        "enabled": True,
        "min_peer_ratio_7": 0.85,
        "min_stock_unchanged_days": 10,
        "min_zero_streak": 10,
        "min_days_of_cover": 14,
        "velocity_bands": ["medium"],
        "score_mult": 0.90,
        "receipt_extra": {"enabled": False},
    }
    out = df.copy()
    out["score"] = out["risk_score"]
    out = apply_fp_demote(out, cfg, score_col="score", risk_col="risk_score")
    return out


def _base_report(
    *,
    mode: str,
    locked: float | None,
    p20: float,
    mismatches: int,
    sub: Path,
    protect8_ref: float | None = None,
    extra: dict | None = None,
) -> dict:
    delta = None if locked is None else round(p20 - float(locked), 6)
    keep_locked = _keep_vs_locked(p20, locked, mismatches=mismatches)
    vs_p8 = _keep_vs_protect8(p20, protect8_ref)
    # For protect8 itself, KEEP = vs locked + membership. For later modes, also require ≥ protect8 when known.
    if mode.startswith("protect8"):
        keep = keep_locked
    else:
        keep = bool(keep_locked and (vs_p8 is not False))
    report = {
        "mode": mode,
        "locked_official_p20": locked,
        "experiment_p20": p20,
        "delta_pp": None if delta is None else round(delta * 100, 4),
        "protect8_ref_p20": protect8_ref,
        "vs_protect8_pp": None
        if protect8_ref is None
        else round((p20 - float(protect8_ref)) * 100, 4),
        "protect_k_set_mismatches": mismatches,
        "gate_protect8_sets_unchanged": mismatches == 0,
        "keep_vs_locked": keep_locked,
        "keep_vs_protect8": vs_p8,
        "keep": keep,
        "verdict": "KEEP" if keep else "KILL",
        "official_untouched": True,
        "submission": str(sub),
    }
    if extra:
        report.update(extra)
    return report


def run_map(out_dir: Path, paths: Paths, cfg: dict, alerts: pd.DataFrame, cand: pd.DataFrame) -> dict:
    truth = _load_truth(cfg)
    detail, summary = build_fp_analysis(
        alerts, truth, candidates=cand if len(cand) else None, start=START, end=END
    )
    prefer = [
        "error_type",
        "date",
        "store_id",
        "sku_id",
        "rank",
        "is_hit",
        "reasons",
        "risk_score",
        "peer_ratio_7",
        "zero_streak",
        "stock_unchanged_days",
        "days_of_cover",
        "velocity_band",
    ]
    cols = [c for c in prefer if c in detail.columns] + [c for c in detail.columns if c not in prefer]
    detail[cols].to_csv(out_dir / "error_map_detail.csv", index=False)
    fp = detail[detail["error_type"] == "false_positive_in_tail"] if len(detail) else detail
    reason_breakdown(fp).to_csv(out_dir / "error_map_fp_reasons.csv", index=False)

    official = read_json(paths.reports / "official_score_dev.json")
    by_date = official.get("precision_at_20_by_date") or {}
    cal = pd.DataFrame([{"date": k, "p20": float(v)} for k, v in by_date.items()]).sort_values("p20")
    cal.to_csv(out_dir / "calendar_p20_by_date.csv", index=False)
    weak = cal.head(15).to_dict(orient="records")

    n_fp = int(summary.get("n_false_positives_rank_9_20", 0))
    n_miss = int(summary.get("n_true_positives_rank_21_40", 0))
    swap_cap = min(n_fp, n_miss)
    approx_pp = (swap_cap / max(int(official.get("n_store_days_scored") or 1183), 1)) / 20.0 * 100.0

    report = {
        "mode": "map",
        "locked_official_p20": official.get("primary_score"),
        "ceiling_p20": official.get("ceiling_precision_at_20"),
        "error_summary": summary,
        "swap_capacity_rows": swap_cap,
        "approx_pp_if_perfect_tail_swaps": round(approx_pp, 3),
        "weak_calendar_days": weak,
        "note": (
            "approx_pp_if_perfect_tail_swaps is an upper-ish bound assuming every FP↔miss "
            "swap is possible on the same store-day (oracle). Real score-only fill will be lower."
        ),
        "official_untouched": True,
    }
    write_json(report, out_dir / "error_map_summary.json")
    (out_dir / "ERROR_MAP.md").write_text(
        "\n".join(
            [
                "# Locked pre-70 error map (read-only)",
                "",
                f"- Locked official P@20: **{report['locked_official_p20']}**",
                f"- Ceiling: **{report['ceiling_p20']}**",
                f"- FP ranks 9–20: **{n_fp}**",
                f"- Missed TPs ranks 21–40: **{n_miss}**",
                f"- Same-day swap capacity (min): **{swap_cap}** (~**{report['approx_pp_if_perfect_tail_swaps']} pp** oracle-ish)",
                "",
                "## Weakest calendar days",
                "",
                *[f"- {r['date']}: P@20={r['p20']:.4f}" for r in weak[:10]],
                "",
                "Official scores / shipped models were **not** modified.",
                "",
            ]
        ),
        encoding="utf-8",
    )
    print(json.dumps(report, indent=2))
    return report


def run_protect8_score_fill(
    out_dir: Path,
    paths: Paths,
    cfg: dict,
    alerts: pd.DataFrame,
    cand: pd.DataFrame,
    *,
    soft_demote: bool = False,
) -> dict:
    name = "protect8_score_fill_softdemote" if soft_demote else "protect8_score_fill"
    merged = protect_head_fill(
        alerts,
        cand,
        score_mult_fn=_soft_fp_mult if soft_demote else None,
    )
    merged = _ensure_export_cols(merged)
    sub = out_dir / f"{name}_predictions.csv"
    export_predictions(merged, _export_cfg(sub), sub)
    score = _run_evaluator(cfg, sub, out_dir / f"{name}_score.json")
    locked = _locked_baseline_p20(paths)
    p20 = float(score.get("primary_score") or 0)
    mismatches = protect8_set_mismatches(alerts, merged, protect_k=PROTECT_K)
    report = _base_report(
        mode=name,
        locked=locked,
        p20=p20,
        mismatches=mismatches,
        sub=sub,
        protect8_ref=None,
    )
    write_json(report, out_dir / f"{name}_report.json")
    print(json.dumps(report, indent=2))
    return report


def run_silence_aware_fill(
    out_dir: Path, paths: Paths, cfg: dict, alerts: pd.DataFrame, cand: pd.DataFrame
) -> dict:
    scfg = dict(SILENCE_DEFAULTS)
    scfg.update((cfg.get("ranking") or {}).get("silence_gate") or {})
    scfg["enabled"] = True
    scfg["protect_k"] = int(scfg.get("protect_k", PROTECT_K))
    scfg["top_k"] = int(scfg.get("top_k", TOP_K))
    merged = build_silence_aware_top_k(alerts, cand, scfg)
    merged = _ensure_export_cols(merged)
    sub = out_dir / "silence_aware_fill_predictions.csv"
    export_predictions(merged, _export_cfg(sub), sub)
    score = _run_evaluator(cfg, sub, out_dir / "silence_aware_fill_score.json")
    locked = _locked_baseline_p20(paths)
    p20 = float(score.get("primary_score") or 0)
    mismatches = protect8_set_mismatches(alerts, merged, protect_k=int(scfg["protect_k"]))
    report = _base_report(
        mode="silence_aware_fill",
        locked=locked,
        p20=p20,
        mismatches=mismatches,
        sub=sub,
        protect8_ref=_protect8_ref_p20(paths),
        extra={"silence_gate": {k: scfg[k] for k in ("protect_k", "top_k", "silent_share_threshold", "silent_score_mult", "max_pad_slots")}},
    )
    write_json(report, out_dir / "silence_aware_fill_report.json")
    print(json.dumps(report, indent=2))
    return report


def run_relative_fill(
    out_dir: Path, paths: Paths, cfg: dict, alerts: pd.DataFrame, cand: pd.DataFrame
) -> dict:
    """Protect8 head + relative-feature blend on fill scores (score-only; no retrain)."""
    rel_cfg = ((cfg.get("ranking") or {}).get("relative_features") or {})
    adjusted = apply_relative_fill_scores(cand, rel_cfg)
    merged = protect_head_fill(alerts, adjusted, list_source_tail="relative_fill")
    merged = _ensure_export_cols(merged)
    sub = out_dir / "relative_fill_predictions.csv"
    export_predictions(merged, _export_cfg(sub), sub)
    score = _run_evaluator(cfg, sub, out_dir / "relative_fill_score.json")
    locked = _locked_baseline_p20(paths)
    p20 = float(score.get("primary_score") or 0)
    mismatches = protect8_set_mismatches(alerts, merged)
    report = _base_report(
        mode="relative_fill",
        locked=locked,
        p20=p20,
        mismatches=mismatches,
        sub=sub,
        protect8_ref=_protect8_ref_p20(paths),
        extra={
            "note": (
                "Score-only relative fill. Full leakage-safe retrain of these features is a "
                "separate gated step (--allow-retrain); not run here."
            ),
        },
    )
    write_json(report, out_dir / "relative_fill_report.json")
    print(json.dumps(report, indent=2))
    return report


def run_conditioned_short_zero(
    out_dir: Path, paths: Paths, cfg: dict, alerts: pd.DataFrame, cand: pd.DataFrame
) -> dict:
    """Protect8 + conditioned short-zero demote on fill (joint evidence)."""
    scfg = dict(SILENCE_DEFAULTS)
    scfg.update((cfg.get("ranking") or {}).get("silence_gate") or {})
    scfg["enabled"] = True
    scfg["protect_k"] = PROTECT_K
    scfg["top_k"] = TOP_K
    scfg["fill_score_mode"] = "silence_adjusted"
    scfg["open_silence_boost"] = {**(scfg.get("open_silence_boost") or {}), "enabled": False}
    scfg["short_streak_demote"] = {**(scfg.get("short_streak_demote") or {}), "enabled": False}
    # Force conditioned block on for this experiment even if yaml default is off
    cond = dict(scfg.get("conditioned_short_zero") or {})
    cond["enabled"] = True
    scfg["conditioned_short_zero"] = cond
    # Prefer open fill via silence-aware builder (also applies conditioned demote)
    merged = build_silence_aware_top_k(alerts, cand, scfg)
    merged = _ensure_export_cols(merged)
    sub = out_dir / "conditioned_short_zero_predictions.csv"
    export_predictions(merged, _export_cfg(sub), sub)
    score = _run_evaluator(cfg, sub, out_dir / "conditioned_short_zero_score.json")
    locked = _locked_baseline_p20(paths)
    p20 = float(score.get("primary_score") or 0)
    mismatches = protect8_set_mismatches(alerts, merged)
    report = _base_report(
        mode="conditioned_short_zero",
        locked=locked,
        p20=p20,
        mismatches=mismatches,
        sub=sub,
        protect8_ref=_protect8_ref_p20(paths),
        extra={"conditioned_short_zero": cond},
    )
    write_json(report, out_dir / "conditioned_short_zero_report.json")
    print(json.dumps(report, indent=2))
    return report


def run_feature_tail_swap(
    out_dir: Path, paths: Paths, cfg: dict, alerts: pd.DataFrame, cand: pd.DataFrame
) -> dict:
    """Start from protect8 fill, then feature-only limited same-day swaps."""
    base = protect_head_fill(alerts, cand)
    swap_cfg = ((cfg.get("ranking") or {}).get("feature_tail_swap") or {})
    swap_cfg = {**swap_cfg, "enabled": True}
    merged, meta = feature_limited_tail_swap(base, cand, swap_cfg)
    merged = _ensure_export_cols(merged)
    sub = out_dir / "feature_tail_swap_predictions.csv"
    export_predictions(merged, _export_cfg(sub), sub)
    score = _run_evaluator(cfg, sub, out_dir / "feature_tail_swap_score.json")
    locked = _locked_baseline_p20(paths)
    p20 = float(score.get("primary_score") or 0)
    mismatches = protect8_set_mismatches(alerts, merged)
    report = _base_report(
        mode="feature_tail_swap",
        locked=locked,
        p20=p20,
        mismatches=mismatches,
        sub=sub,
        protect8_ref=_protect8_ref_p20(paths),
        extra={"swap_meta": meta},
    )
    write_json(report, out_dir / "feature_tail_swap_report.json")
    print(json.dumps(report, indent=2))
    return report


def run_oracle_tail_swap(
    out_dir: Path, paths: Paths, cfg: dict, alerts: pd.DataFrame, cand: pd.DataFrame
) -> dict:
    """Analysis-only: swap FP ranks 9–20 with missed TPs 21–40 same store-day (uses truth)."""
    truth = _load_truth(cfg)
    pos = _truth_pos(truth)
    if cand is None or cand.empty:
        raise RuntimeError("candidates required for oracle_tail_swap")

    a = alerts.copy()
    a["is_hit"] = [(d, s, k) in pos for d, s, k in zip(a["date"], a["store_id"], a["sku_id"], strict=False)]
    c = cand.copy()
    c["is_hit"] = [(d, s, k) in pos for d, s, k in zip(c["date"], c["store_id"], c["sku_id"], strict=False)]
    missed = c[(c["rank"] > TOP_K) & (c["rank"] <= 40) & c["is_hit"]].copy()

    rows: list[pd.DataFrame] = []
    n_swaps = 0
    for (date, store), g in a.groupby(["date", "store_id"]):
        g = g.sort_values("rank").copy()
        head = g[g["rank"] <= PROTECT_K]
        tail = g[(g["rank"] > PROTECT_K) & (g["rank"] <= TOP_K)].copy()
        fps = tail[~tail["is_hit"]].sort_values("rank", ascending=False)
        pool = missed[(missed["date"] == date) & (missed["store_id"] == store)].sort_values(
            "risk_score", ascending=False
        )
        used = set(g["sku_id"])
        pool = pool[~pool["sku_id"].isin(used)]
        replace_n = min(len(fps), len(pool))
        if replace_n:
            drop_ids = set(fps.head(replace_n)["sku_id"])
            add = pool.head(replace_n).copy()
            keep_tail = tail[~tail["sku_id"].isin(drop_ids)]
            add["reasons"] = "oracle_tail_swap"
            new_tail = pd.concat([keep_tail, add], ignore_index=True, sort=False)
            n_swaps += replace_n
        else:
            new_tail = tail
        part = pd.concat([head, new_tail], ignore_index=True, sort=False)
        part = part.copy()
        part["rank"] = range(1, len(part) + 1)
        rows.append(part)

    merged = pd.concat(rows, ignore_index=True, sort=False)
    merged = _ensure_export_cols(merged)
    sub = out_dir / "oracle_tail_swap_predictions.csv"
    export_predictions(merged, _export_cfg(sub), sub)
    score = _run_evaluator(cfg, sub, out_dir / "oracle_tail_swap_score.json")
    locked = _locked_baseline_p20(paths)
    p20 = float(score.get("primary_score") or 0)
    report = {
        "mode": "oracle_tail_swap",
        "WARNING": "Uses public-dev truth to choose swaps — NOT shippable; analysis bound only.",
        "locked_official_p20": locked,
        "oracle_p20": p20,
        "delta_pp": None if locked is None else round((p20 - float(locked)) * 100, 4),
        "n_swaps": n_swaps,
        "official_untouched": True,
        "do_not_promote": True,
        "keep": False,
        "verdict": "BOUND_ONLY",
    }
    write_json(report, out_dir / "oracle_tail_swap_report.json")
    print(json.dumps(report, indent=2))
    return report


def promote_protect8(paths: Paths, cfg: dict, *, source_dir: Path | None = None) -> dict:
    """Copy KEEP protect8 artifacts into reports/protect8_promoted/. Never touches official score."""
    locked = _locked_baseline_p20(paths)
    if source_dir is None:
        latest = paths.reports / "pre70_surgery" / "LATEST"
        if latest.is_file():
            source_dir = paths.reports / "pre70_surgery" / latest.read_text(encoding="utf-8").strip()
        elif latest.is_dir():
            source_dir = latest
        else:
            raise FileNotFoundError("No pre70_surgery/LATEST — run --mode protect8_score_fill first")
    report_path = source_dir / "protect8_score_fill_report.json"
    pred_path = source_dir / "protect8_score_fill_predictions.csv"
    score_path = source_dir / "protect8_score_fill_score.json"
    if not report_path.exists() or not pred_path.exists() or not score_path.exists():
        raise FileNotFoundError(f"Missing protect8 artifacts under {source_dir}")
    report = read_json(report_path)
    if not report.get("keep"):
        raise RuntimeError(f"Refusing promote — report keep=false: {report}")
    if not report.get("gate_protect8_sets_unchanged"):
        raise RuntimeError("Refusing promote — Top-8 membership gate failed")
    p20 = float(report.get("experiment_p20") or 0)
    if locked is not None and p20 < float(locked) - EPS:
        raise RuntimeError(f"Refusing promote — p20 {p20} < locked {locked}")

    # Re-score once more into promote dir (KEEP holds twice)
    dest = paths.reports / "protect8_promoted" / _stamp()
    dest.mkdir(parents=True, exist_ok=True)
    dest_pred = dest / "protect8_score_fill_predictions.csv"
    shutil.copy2(pred_path, dest_pred)
    score2 = _run_evaluator(cfg, dest_pred, dest / "protect8_score_fill_score.json")
    p20_b = float(score2.get("primary_score") or 0)
    if abs(p20_b - p20) > 0.002:
        raise RuntimeError(f"Re-score drift: first={p20} second={p20_b} — refusing promote")
    if locked is not None and p20_b < float(locked) - EPS:
        raise RuntimeError("Second score failed KEEP vs locked")

    promo_report = {
        **report,
        "promoted_at": datetime.now(timezone.utc).isoformat(),
        "rescore_p20": p20_b,
        "keep_twice": True,
        "official_score_dev_untouched": True,
        "pre70_lock_untouched": True,
        "submission_copy": str(paths.root / "outputs" / "submission" / "R1_predictions_dev_protect8.csv"),
    }
    write_json(promo_report, dest / "protect8_score_fill_report.json")
    shutil.copy2(dest / "protect8_score_fill_score.json", dest / "score.json")

    latest = paths.reports / "protect8_promoted" / "LATEST"
    if latest.exists() or latest.is_symlink():
        try:
            latest.unlink()
        except OSError:
            pass
    try:
        latest.symlink_to(dest.name, target_is_directory=True)
    except OSError:
        latest.write_text(dest.name, encoding="utf-8")

    ship = paths.root / "outputs" / "submission" / "R1_predictions_dev_protect8.csv"
    ship.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(dest_pred, ship)

    # Confirm official untouched
    locked_after = _locked_baseline_p20(paths)
    if locked != locked_after:
        raise RuntimeError("official_score_dev.json changed during promote — abort")

    print(json.dumps(promo_report, indent=2))
    return promo_report


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=None)
    ap.add_argument(
        "--mode",
        choices=(
            "map",
            "protect8_score_fill",
            "protect8_score_fill_soft",
            "silence_aware_fill",
            "relative_fill",
            "conditioned_short_zero",
            "feature_tail_swap",
            "oracle_tail_swap",
            "all",
            "none",
        ),
        default="none",
    )
    ap.add_argument(
        "--promote-protect8",
        action="store_true",
        help="Copy KEEP protect8 to reports/protect8_promoted + submission CSV; never writes official_score_dev",
    )
    ap.add_argument(
        "--allow-retrain",
        action="store_true",
        help="Reserved: refuse full retrain here; prints leakage-safe instructions only",
    )
    args = ap.parse_args()
    cfg = load_config(args.config)
    paths = Paths.from_config(cfg)
    lock = bool((cfg.get("training") or {}).get("pre70_lock", False))
    if not lock:
        log.warning("pre70_lock is false — still refusing to write official artifacts from this script")

    if args.allow_retrain:
        print(
            json.dumps(
                {
                    "refused": True,
                    "reason": (
                        "Full retrain must use injection-only selection and must not maximize "
                        "public-dev. Relative features are implemented in src/relative_features.py; "
                        "wire into MODEL_FEATURES only after a dedicated ladder step with "
                        "training.pre70_force_overwrite. This surgery script will not unlock pre70."
                    ),
                },
                indent=2,
            )
        )
        if args.mode == "none" and not args.promote_protect8:
            return 0

    stamp = _stamp()
    out_dir = paths.reports / "pre70_surgery" / stamp
    results: dict = {"stamp": stamp, "modes": {}}

    if args.mode != "none":
        out_dir.mkdir(parents=True, exist_ok=True)
        latest = paths.reports / "pre70_surgery" / "LATEST"
        if latest.exists() or latest.is_symlink():
            try:
                latest.unlink()
            except OSError:
                pass
        try:
            latest.symlink_to(out_dir.name, target_is_directory=True)
        except OSError:
            latest.write_text(stamp, encoding="utf-8")

        locked_before = _locked_baseline_p20(paths)
        results["locked_p20_before"] = locked_before
        alerts = _load_alerts(paths)
        need_cand = True
        cand = _load_candidates(paths) if need_cand else pd.DataFrame()

        modes = (
            [
                "map",
                "protect8_score_fill",
                "protect8_score_fill_soft",
                "relative_fill",
                "conditioned_short_zero",
                "feature_tail_swap",
                "oracle_tail_swap",
            ]
            if args.mode == "all"
            else [args.mode]
        )
        for m in modes:
            if m == "map":
                results["modes"]["map"] = run_map(out_dir, paths, cfg, alerts, cand)
            elif m == "protect8_score_fill":
                results["modes"]["protect8_score_fill"] = run_protect8_score_fill(
                    out_dir, paths, cfg, alerts, cand, soft_demote=False
                )
            elif m == "protect8_score_fill_soft":
                results["modes"]["protect8_score_fill_soft"] = run_protect8_score_fill(
                    out_dir, paths, cfg, alerts, cand, soft_demote=True
                )
            elif m == "silence_aware_fill":
                results["modes"]["silence_aware_fill"] = run_silence_aware_fill(
                    out_dir, paths, cfg, alerts, cand
                )
            elif m == "relative_fill":
                results["modes"]["relative_fill"] = run_relative_fill(out_dir, paths, cfg, alerts, cand)
            elif m == "conditioned_short_zero":
                results["modes"]["conditioned_short_zero"] = run_conditioned_short_zero(
                    out_dir, paths, cfg, alerts, cand
                )
            elif m == "feature_tail_swap":
                results["modes"]["feature_tail_swap"] = run_feature_tail_swap(
                    out_dir, paths, cfg, alerts, cand
                )
            elif m == "oracle_tail_swap":
                results["modes"]["oracle_tail_swap"] = run_oracle_tail_swap(
                    out_dir, paths, cfg, alerts, cand
                )

        locked_after = _locked_baseline_p20(paths)
        results["locked_p20_after"] = locked_after
        results["official_score_unchanged"] = locked_before == locked_after
        write_json(results, out_dir / "surgery_summary.json")
        if locked_before is not None and locked_after != locked_before:
            log.error("official_score_dev.json changed unexpectedly!")
            return 2
        print(
            json.dumps(
                {
                    "out_dir": str(out_dir),
                    "official_score_unchanged": results["official_score_unchanged"],
                    "locked_p20": locked_after,
                },
                indent=2,
            )
        )

    if args.promote_protect8:
        src = out_dir if (args.mode in ("protect8_score_fill", "all") and out_dir.exists()) else None
        try:
            promote_protect8(paths, cfg, source_dir=src)
        except Exception as exc:
            log.error("promote_protect8 failed: %s", exc)
            return 1

    if args.mode == "none" and not args.promote_protect8 and not args.allow_retrain:
        ap.print_help()
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
