"""Phase 2 — Write reports/false_positive_analysis.csv (+ reason summary).

py -3.11 scripts/run_fp_analysis.py --config configs/real.yaml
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
from src.error_analysis import build_fp_analysis, reason_breakdown  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=None)
    ap.add_argument("--start", default="2026-06-04")
    ap.add_argument("--end", default="2026-09-02")
    args = ap.parse_args()
    cfg = load_config(args.config)
    paths = Paths.from_config(cfg)
    alerts = pd.read_parquet(paths.processed / "alerts.parquet")
    truth = pd.read_csv(resolve(Path(cfg["dataset"]["base_dir"]) / "dev_truth.csv"))
    candidates = None
    # Optional: if scored panel exists, sample columns for ranks 21–40 (DuckDB would be better;
    # for Phase 2 we only need candidates that are positive — use panel filter if small enough).
    # Skip full panel load when huge; missed-TP section may be empty then.
    panel_path = paths.scored_panel
    if panel_path.exists() and panel_path.stat().st_size < 800_000_000:
        try:
            import duckdb

            q = f"""
            SELECT date, CAST(store_id AS VARCHAR) AS store_id, CAST(sku_id AS VARCHAR) AS sku_id,
                   risk_hybrid
            FROM read_parquet('{str(panel_path).replace(chr(92), "/")}')
            WHERE date >= ? AND date <= ? AND COALESCE(candidate, TRUE) = TRUE
            """
            candidates = duckdb.execute(q, [args.start, args.end]).df()
        except Exception as exc:
            print(f"candidate load skipped: {exc}", file=sys.stderr)

    detail, summary = build_fp_analysis(
        alerts,
        truth,
        candidates=candidates,
        start=args.start,
        end=args.end,
    )
    out_dir = paths.reports
    out_dir.mkdir(parents=True, exist_ok=True)
    detail_path = out_dir / "false_positive_analysis.csv"
    # Keep a manageable column set
    prefer = [
        "error_type",
        "date",
        "store_id",
        "sku_id",
        "rank",
        "is_hit",
        "reasons",
        "short_reason",
        "risk_score",
        "score",
        "product_name",
        "peer_ratio_7",
        "zero_streak",
        "surprise",
        "velocity_band",
    ]
    cols = [c for c in prefer if c in detail.columns] + [c for c in detail.columns if c not in prefer]
    detail[cols].to_csv(detail_path, index=False)
    reasons = reason_breakdown(detail[detail["error_type"] == "false_positive_in_tail"] if len(detail) else detail)
    reasons.to_csv(out_dir / "false_positive_reason_breakdown.csv", index=False)
    (out_dir / "false_positive_analysis_summary.json").write_text(
        json.dumps(summary, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(summary, indent=2))
    print(f"Wrote {detail_path} ({len(detail)} rows)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
