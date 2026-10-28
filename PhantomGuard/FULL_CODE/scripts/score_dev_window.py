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

from src.config import Paths, data_path, load_config, resolve  # noqa: E402
from src.pipeline import export_predictions  # noqa: E402
from src.ranking import day_to_day_overlap, ensure_k_per_store_day, rank_top_k  # noqa: E402
from src.utils import read_json, write_json  # noqa: E402

import pandas as pd  # noqa: E402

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
        rows.append({
            "store_id": str(sid),
            "precision_at_20": float(p),
            "format": r.get("format", ""),
            "city_tier": r.get("city_tier", ""),
        })
    if not rows:
        return {"available": False, "reason": "no overlapping store ids"}
    frame = pd.DataFrame(rows)

    def _agg(col: str) -> dict:
        if col not in frame.columns or frame[col].fillna("").eq("").all():
            return {}
        g = frame.groupby(col)["precision_at_20"]
        return {str(k): {"mean_p20": round(float(v.mean()), 4), "n_stores": int(v.size)}
                for k, v in g}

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
        f"| Metric | Value |",
        f"|---|---:|",
        f"| Precision@20 (primary) | {p} |",
        f"| Pack baseline (approx.) | {base:.2f} |",
        f"| vs baseline (pp) | {(p - base) * 100 if p is not None else 'n/a':.2f} |"
        if p is not None else f"| vs baseline (pp) | n/a |",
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
    lines += [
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
    args = ap.parse_args()

    cfg = load_config(args.config)
    paths = Paths.from_config(cfg)
    meta = read_json(paths.metadata)
    if not meta or not paths.scored_panel.exists():
        sys.exit("Run scripts/run_pipeline.py first so scored_panel.parquet exists.")

    det = meta["primary_detector"]
    fill = bool(cfg["ranking"].get("fill_short_lists", True))
    p = pd.read_parquet(paths.scored_panel)
    start, end = pd.Timestamp(args.start), pd.Timestamp(args.end)
    p = p[(p["date"] >= start) & (p["date"] <= end)]
    k = int(cfg["ranking"]["top_k"])
    alerts = rank_top_k(p, det, k, fill_short_lists=fill)
    alerts = ensure_k_per_store_day(
        alerts, p, det, k, p["date"].unique(), p["store_id"].astype(str).unique(),
    )
    out = paths.root / args.out if not Path(args.out).is_absolute() else Path(args.out)
    export_cfg = dict(cfg)
    export_cfg["export"] = {
        "path": str(out.relative_to(paths.root) if out.is_relative_to(paths.root) else out),
        "columns": {
            "date": "date", "store_id": "store_id", "sku_id": "sku_id",
            "rank": "rank", "confidence": "confidence", "reason": "reasons",
        },
    }
    # reasons may be absent on scored_panel ranks — export_predictions fills empty if needed
    if "reasons" not in alerts.columns:
        alerts = alerts.copy()
        alerts["reasons"] = "ranked candidate (dev export)"
    export_predictions(alerts, export_cfg, out)
    print(f"Wrote {len(alerts):,} rows -> {out}")
    sizes = alerts.groupby(["date", "store_id"]).size()
    print(f"Store-days: {len(sizes):,} | mean rows: {sizes.mean():.2f} | "
          f"short (<20): {int((sizes < 20).sum())} | full (20): {int((sizes == 20).sum())}")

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
    if proc.returncode != 0:
        sys.exit(proc.returncode)

    score = read_json(score_out) or {}
    leakage = (meta.get("supervised") or {}).get("leakage_protocol") or (
        "Early stopping / class-weight use injection labels on val only; "
        "public labels do not mark validation rows."
    )
    extras = {
        "leakage_protocol": leakage,
        "list_behavior": day_to_day_overlap(alerts),
        "fairness": _fairness_slices(score, data_path(cfg, "stores")),
        "baseline_dev_p20_approx": BASELINE_DEV_P20,
        "fill_short_lists": fill,
        "n_alert_rows": int(len(alerts)),
    }
    bundle = {**score, "extras": extras}
    write_json(bundle, paths.reports / "official_score_dev_full.json")
    report = _write_report(paths, score, extras)
    print(f"Saved score JSON -> {score_out}")
    print(f"Saved full report -> {report}")
    if score.get("primary_score") is not None:
        p20 = float(score["primary_score"])
        print(f"PRIMARY precision@20 = {p20:.4f}  |  baseline~{BASELINE_DEV_P20:.2f}  |  "
              f"ceiling={score.get('ceiling_precision_at_20')}  |  "
              f"share_of_ceiling={score.get('primary_score_as_share_of_ceiling')}")


if __name__ == "__main__":
    main()
