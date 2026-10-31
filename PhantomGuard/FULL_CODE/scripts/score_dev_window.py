"""Local self-check on public TalentAP labels (dev window only).

Hidden test labels are not in the pack. This script exports predictions for
2026-06-04 → 2026-09-02, runs official evaluate.py against data/raw/dev_truth.csv,
and writes a judge-facing report with baseline/ceiling/recall, day-to-day behaviour,
and fairness slices (format / city_tier).

Leakage protocol (must match train_model.py): the supervised model does not use
public labels on the validation window for early stopping or class-weight selection.
This score is therefore out-of-sample for those labels under that protocol. Re-run the
pipeline after pulling these changes before treating the number as final.

    py -3.11 scripts/score_dev_window.py --config configs/real.yaml
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd  # noqa: E402

from src.anomaly_detection import apply_hybrid_weight, resolve_hybrid_weight  # noqa: E402
from src.config import Paths, data_path, load_config, resolve  # noqa: E402
from src.pipeline import export_predictions  # noqa: E402
from src.ranking import day_to_day_overlap, ensure_k_per_store_day, rank_top_k  # noqa: E402
from src.utils import read_json, write_json  # noqa: E402

# Pack README: the official zero-sales-run baseline scores about 0.40 on dev.
BASELINE_DEV_P20 = 0.40


def _fairness_slices(score: dict, stores_path: Path | None) -> dict:
    by_store = score.get("precision_at_20_by_store") or {}
    if not by_store or stores_path is None or not stores_path.exists():
        return {"available": False, "reason": "need precision_at_20_by_store and store_master.csv"}
    stores = pd.read_csv(stores_path, dtype=str)
    sid_col = "store_id" if "store_id" in stores.columns else stores.columns[0]
    stores[sid_col] = stores[sid_col].astype(str)
    rows = []
    for sid, p in by_store.items():
        m = stores[stores[sid_col] == str(sid)]
        if m.empty:
            continue
        r = m.iloc[0]
        rows.append(
            {
                "store_id": str(sid),
                "precision_at_20": float(p),
                "format": r.get("format", ""),
                "city_tier": r.get("city_tier", ""),
            }
        )
    if not rows:
        return {"available": False, "reason": "no overlapping store ids"}
    frame = pd.DataFrame(rows)

    def _agg(col: str) -> dict:
        if col not in frame.columns or frame[col].fillna("").eq("").all():
            return {}
        g = frame.groupby(col)["precision_at_20"]
        return {str(k): {"mean_p20": round(float(v.mean()), 4), "n_stores": int(v.size)} for k, v in g}

    return {
        "available": True,
        "by_format": _agg("format"),
        "by_city_tier": _agg("city_tier"),
        "n_stores_scored": int(len(frame)),
        "note": "Mean of evaluate.py per-store precision@20 (already averaged over that store's days).",
    }


def _write_report(paths: Paths, score: dict, extras: dict) -> Path:
    out = paths.reports / "dev_score.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    p = score.get("primary_score")
    ceil = score.get("ceiling_precision_at_20")
    share = score.get("primary_score_as_share_of_ceiling")
    base = BASELINE_DEV_P20
    lines = [
        "# Public-dev score (official evaluate.py)",
        "",
        "Window: **2026-06-04 → 2026-09-02** against `data/raw/dev_truth.csv`.",
        "Hidden test labels are not scored here.",
        "",
        "## Leakage protocol",
        "",
        extras.get("leakage_protocol", ""),
        "",
        "## Primary metrics",
        "",
        "| Metric | Value |",
        "|---|---:|",
        f"| Precision@20 (primary) | {p} |",
        f"| Pack baseline (approx.) | {base:.2f} |",
        f"| vs baseline (pp) | {(p - base) * 100 if p is not None else 'n/a':.2f} |"
        if p is not None
        else "| vs baseline (pp) | n/a |",
        f"| Ceiling precision@20 | {ceil} |",
        f"| Share of ceiling | {share} |",
        f"| Row recall | {score.get('row_recall')} |",
        f"| Episode recall | {score.get('episode_recall')} |",
        f"| Flags on delisted decoys | {score.get('share_of_flags_on_delisted_decoys')} |",
        f"| Mean rows / scored store-day | {score.get('mean_rows_per_scored_store_day')} |",
        f"| Store-days missing rows | {score.get('n_store_days_missing')} |",
        "",
        f"- Submitted rows scored: {score.get('n_submitted_rows_scored')}",
        f"- Hits: {score.get('n_hits')} of {score.get('n_positive_rows_in_truth')} positive rows",
        "",
        "## Confidence column",
        "",
        "CSV `confidence` is **risk_score / 100** (ordering scale for `evaluate.py`), "
        "**not** a calibrated probability that the shelf is empty.",
        "",
    ]
    # Fix the vs-baseline line formatting mess above — rebuild cleanly
    lines = [
        "# Public-dev score (official evaluate.py)",
        "",
        "Window: **2026-06-04 → 2026-09-02** against `data/raw/dev_truth.csv`.",
        "Hidden test labels are not scored here.",
        "",
        "## Leakage protocol",
        "",
        extras.get("leakage_protocol", ""),
        "",
        "## Primary metrics",
        "",
        "| Metric | Value |",
        "|---|---:|",
        f"| Precision@20 (primary) | {p} |",
        f"| Pack baseline (approx.) | {base:.2f} |",
    ]
    if p is not None:
        lines.append(f"| vs baseline (percentage points) | {(p - base) * 100:.2f} |")
    lines += [
        f"| Ceiling precision@20 | {ceil} |",
        f"| Share of ceiling | {share} |",
        f"| Row recall | {score.get('row_recall')} |",
        f"| Episode recall | {score.get('episode_recall')} |",
        f"| Flags on delisted decoys | {score.get('share_of_flags_on_delisted_decoys')} |",
        f"| Mean rows / scored store-day | {score.get('mean_rows_per_scored_store_day')} |",
        f"| Store-days missing rows | {score.get('n_store_days_missing')} |",
        "",
        f"- Submitted rows scored: {score.get('n_submitted_rows_scored')}",
        f"- Hits: {score.get('n_hits')} of {score.get('n_positive_rows_in_truth')} positive rows",
        "",
        "## Shortlist trust (P1 local)",
        "",
        "Mean hits/cutoff over store-days using `rank <= cutoff` on the same Top-20 list. "
        "Not a second official evaluate.py run.",
        "",
        "| Cutoff | Precision |",
        "|---|---:|",
    ]
    sl = extras.get("shortlist_precision") or {}
    for c in (5, 8, 20):
        lines.append(f"| Precision@{c} | {sl.get(f'precision_at_{c}')} |")
    lines += [
        "",
        f"Experiment ID: `{extras.get('experiment_id', 'n/a')}`",
        "",
        "## Confidence column",
        "",
        "CSV `confidence` is **risk_score / 100** (ordering scale for `evaluate.py`), "
        "**not** a calibrated probability that the shelf is empty.",
        "",
        "## Day-to-day list behaviour",
        "",
    ]
    lb = extras.get("list_behavior") or {}
    if lb.get("available"):
        lines += [
            f"- Consecutive store-day pairs: {lb['n_consecutive_store_day_pairs']:,}",
            f"- Mean Jaccard overlap with previous day: {lb['mean_jaccard_overlap']:.1%}",
            f"- Mean share of SKUs new vs previous day: {lb['mean_share_new_skus']:.1%}",
            f"- {lb['note']}",
            "",
        ]
    else:
        lines += [f"Not available: {lb.get('reason', 'n/a')}", ""]

    fair = extras.get("fairness") or {}
    lines += ["## Fairness slices (Responsibility)", ""]
    if fair.get("available"):
        lines.append("Mean per-store precision@20 by store format:")
        lines.append("")
        lines.append("| Format | Mean P@20 | Stores |")
        lines.append("|---|---:|---:|")
        for name, v in sorted((fair.get("by_format") or {}).items()):
            lines.append(f"| {name} | {v['mean_p20']:.4f} | {v['n_stores']} |")
        lines.append("")
        lines.append("Mean per-store precision@20 by city tier:")
        lines.append("")
        lines.append("| City tier | Mean P@20 | Stores |")
        lines.append("|---|---:|---:|")
        for name, v in sorted((fair.get("by_city_tier") or {}).items()):
            lines.append(f"| {name} | {v['mean_p20']:.4f} | {v['n_stores']} |")
        lines.append("")
        lines.append(fair.get("note", ""))
    else:
        lines.append(f"Not available: {fair.get('reason', 'n/a')}")

    ep = extras.get("episode_timing") or {}
    lines += ["", "## Episode timing (Phase 3 local diagnostic)", ""]
    if ep.get("available"):
        lines += [
            f"- Episodes: {ep['n_episodes']:,} · detected {ep['n_detected']:,} · missed {ep['n_missed']:,}",
            f"- Episode recall: {ep['episode_recall']:.4f}",
            f"- Early catch (delay ≤ {ep['early_max_delay_days']}d) share of all: {ep['share_early_of_all']:.4f}",
            f"- Late catch share of all: {ep['share_late_of_all']:.4f}",
            f"- Median detection delay (detected only): {ep['detection_delay_median_days']}",
            f"- {ep.get('note', '')}",
            "",
        ]
    else:
        lines += [f"Not available: {ep.get('reason', 'n/a')}", ""]

    ts = extras.get("time_slices") or {}
    lines += ["## Time-window slices (Phase 3)", ""]
    if ts.get("available"):
        lines += ["| Slice | Start | End | P@K (local) | Episode recall | Alerts |", "|---:|---|---|---:|---:|---:|"]
        for row in ts.get("slices") or []:
            p20 = row.get("precision_at_k_fixed_k")
            er = row.get("event_recall")
            lines.append(
                f"| {row['slice']} | {row['start']} | {row['end']} | "
                f"{'—' if p20 is None else f'{p20:.4f}'} | "
                f"{'—' if er is None else f'{er:.4f}'} | {row.get('alerts', 0)} |"
            )
        lines += ["", ts.get("note", ""), ""]
    else:
        lines += [f"Not available: {ts.get('reason', 'n/a')}", ""]

    lp = extras.get("list_priority") or {}
    lines += [
        "## List priority (Phase 1–2)",
        "",
        f"- Enabled: **{bool(lp.get('enabled'))}**",
        "- Soft multipliers only (early urgency / promo boost / slow demote). Missing sales are never treated as zero.",
        "",
        "## Revenue disclaimer",
        "",
        "Any ₹ figures elsewhere in the app/report apply assumptions to **all alerts**, not confirmed hits, "
        "and use an assumed recovery rate. Do not treat them as measured savings.",
        "",
    ]
    out.write_text("\n".join(lines), encoding="utf-8")
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description="Score the public dev window with official evaluate.py")
    ap.add_argument("--config", default=None)
    ap.add_argument("--start", default="2026-06-04")
    ap.add_argument("--end", default="2026-09-02")
    ap.add_argument("--out", default="outputs/submission/R1_predictions_dev.csv")
    ap.add_argument("--force", action="store_true", help="Allow overwrite when training.pre70_lock is on")
    ap.add_argument(
        "--allow-rebuild-from-panel",
        action="store_true",
        help=(
            "Required with --force when official list was protect8-promoted. "
            "Rebuilds strata/panel ranking (NOT protect8 fill) and will drop official P@20 unless intentional."
        ),
    )
    args = ap.parse_args()

    cfg = load_config(args.config)
    paths = Paths.from_config(cfg)
    meta = read_json(paths.metadata)
    if not meta or not paths.scored_panel.exists():
        sys.exit("Run scripts/run_pipeline.py first so scored_panel.parquet exists.")

    score = read_json(paths.reports / "official_score_dev.json") or {}
    full = read_json(paths.reports / "official_score_dev_full.json") or {}
    protect8_official = bool((full.get("extras") or {}).get("protect8_promote"))

    if meta.get("pre70_promoted") and bool((cfg.get("training") or {}).get("pre70_lock", False)) and not args.force:
        sys.exit(
            "pre70_lock: refusing to re-score so official P@20 stays stable "
            f"(current primary_score={score.get('primary_score')}). Pass --force to override."
        )
    if protect8_official and args.force and not args.allow_rebuild_from_panel:
        sys.exit(
            "official list is protect8-promoted "
            f"(primary_score={score.get('primary_score')}). "
            "`score_dev_window --force` rebuilds panel/strata ranking and would replace protect8. "
            "Re-run with --allow-rebuild-from-panel only if intentional, "
            "or use scripts/promote_protect8_official.py to refresh the official protect8 score."
        )

    det = meta["primary_detector"]
    fill = bool(cfg["ranking"].get("fill_short_lists", True))
    list_prio = (cfg.get("ranking") or {}).get("list_priority")
    list_strata = (cfg.get("ranking") or {}).get("list_strata")
    hybrid_w = resolve_hybrid_weight(cfg, meta)
    p = pd.read_parquet(paths.scored_panel)
    start, end = pd.Timestamp(args.start), pd.Timestamp(args.end)
    p = p[(p["date"] >= start) & (p["date"] <= end)]
    # Phase 5: allow config/meta hybrid weight without rebuilding the panel (uses existing risks).
    if det == "hybrid" and "risk_supervised" in p.columns and "risk_statistical" in p.columns:
        p = apply_hybrid_weight(p, hybrid_w)
    k = int(cfg["ranking"]["top_k"])
    fp_demote = (cfg.get("ranking") or {}).get("fp_demote")
    alerts = rank_top_k(
        p,
        det,
        k,
        fill_short_lists=fill,
        list_priority_cfg=list_prio,
        list_strata_cfg=list_strata,
        fp_demote_cfg=fp_demote,
    )
    alerts = ensure_k_per_store_day(
        alerts,
        p,
        det,
        k,
        p["date"].unique(),
        p["store_id"].astype(str).unique(),
    )
    from src.protected_shortlist import maybe_apply_protected_shortlist  # noqa: E402

    alerts, gate = maybe_apply_protected_shortlist(
        alerts,
        cfg,
        root=Path(__file__).resolve().parents[1],
    )
    if gate is not None:
        print(f"Protected shortlist applied (unchanged_order={gate.get('unchanged_order')}).")
    out = paths.root / args.out if not Path(args.out).is_absolute() else Path(args.out)
    export_cfg = dict(cfg)
    export_cfg["export"] = {
        "path": str(out.relative_to(paths.root) if out.is_relative_to(paths.root) else out),
        "columns": {
            "date": "date",
            "store_id": "store_id",
            "sku_id": "sku_id",
            "rank": "rank",
            "confidence": "confidence",
            "reason": "reasons",
        },
    }
    # reasons may be absent on scored_panel ranks — export_predictions fills empty if needed
    if "reasons" not in alerts.columns:
        alerts = alerts.copy()
        alerts["reasons"] = "ranked candidate (dev export)"
    export_predictions(alerts, export_cfg, out)
    print(f"Wrote {len(alerts):,} rows -> {out}")
    sizes = alerts.groupby(["date", "store_id"]).size()
    print(
        f"Store-days: {len(sizes):,} | mean rows: {sizes.mean():.2f} | "
        f"short (<20): {int((sizes < 20).sum())} | full (20): {int((sizes == 20).sum())}"
    )

    truth = resolve(Path(cfg["dataset"]["base_dir"]) / "dev_truth.csv")
    evaluator = resolve(cfg["evaluation"]["official_evaluator_path"])
    if not evaluator.exists():
        sys.exit(f"Official evaluator not found: {evaluator}")
    if not truth or not truth.exists():
        sys.exit(f"dev_truth.csv not found under {cfg['dataset']['base_dir']}")
    score_out = paths.reports / "official_score_dev.json"
    score_out.parent.mkdir(parents=True, exist_ok=True)
    cmd = [sys.executable, str(evaluator), "--submission", str(out), "--truth", str(truth), "--out", str(score_out)]
    print("Running:", " ".join(cmd))
    proc = subprocess.run(cmd, capture_output=True, text=True, cwd=str(evaluator.parent))
    print(proc.stdout)
    if proc.stderr:
        print(proc.stderr, file=sys.stderr)
    if proc.returncode != 0:
        sys.exit(proc.returncode)

    score = read_json(score_out) or {}
    leakage = (meta.get("supervised") or {}).get("leakage_protocol") or (
        "Early stopping / class-weight use injection labels on val only; public labels do not mark validation rows."
    )
    # Phase 3 — local episode timing + time thirds (same alerts; not a second official CLI run).
    from src.evaluation import (
        episode_timing_breakdown,
        precision_at_rank_cutoffs,
        time_window_precision_slices,
    )

    truth_df = pd.read_csv(truth)
    truth_df["date"] = pd.to_datetime(truth_df["date"])
    for c in ("store_id", "sku_id"):
        truth_df[c] = truth_df[c].astype(str)
    if "label_type" in truth_df.columns:
        truth_df = truth_df[truth_df["label_type"].astype(str).isin(["phantom", "misplaced"])]
    truth_df = truth_df[["date", "store_id", "sku_id"]].drop_duplicates()
    episode_diag = episode_timing_breakdown(alerts, truth_df, early_max_delay_days=1)
    time_slices = time_window_precision_slices(alerts, truth_df, k, n_slices=3)
    # P1 — shortlist trust (local; official primary remains precision@20).
    shortlist = precision_at_rank_cutoffs(alerts, truth_df, cutoffs=(5, 8, 20))
    extras = {
        "leakage_protocol": leakage,
        "list_behavior": day_to_day_overlap(alerts),
        "fairness": _fairness_slices(score, data_path(cfg, "stores")),
        "baseline_dev_p20_approx": BASELINE_DEV_P20,
        "fill_short_lists": fill,
        "list_priority": list_prio or {"enabled": False},
        "list_strata": list_strata or {"enabled": False},
        "hybrid_supervised_weight": hybrid_w,
        "n_alert_rows": int(len(alerts)),
        "episode_timing": episode_diag,
        "time_slices": time_slices,
        "shortlist_precision": shortlist,
        "experiment_id": "E0_baseline_pre_E1_retrain",
        "phase5_note": (
            "New supervised features / LambdaRank need a full train. Hybrid weight alone can be "
            "A/B'd here via ranking.hybrid_supervised_weight without rebuilding the panel; do not "
            "pick that weight from this public-dev score (leakage)."
        ),
    }
    bundle = {**score, "extras": extras}
    write_json(bundle, paths.reports / "official_score_dev_full.json")
    report = _write_report(paths, score, extras)
    print(f"Saved score JSON -> {score_out}")
    print(f"Saved full report -> {report}")
    if score.get("primary_score") is not None:
        p20 = float(score["primary_score"])
        print(
            f"PRIMARY precision@20 = {p20:.4f}  |  baseline~{BASELINE_DEV_P20:.2f}  |  "
            f"ceiling={score.get('ceiling_precision_at_20')}  |  "
            f"share_of_ceiling={score.get('primary_score_as_share_of_ceiling')}"
        )


if __name__ == "__main__":
    main()
