"""Export top-K predictions in the evaluator format (columns configured in export.columns).

    python scripts/export_predictions.py                         # test split, primary detector
    python scripts/export_predictions.py --start 2026-04-01 --end 2026-06-30 --detector statistical
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.config import Paths, load_config  # noqa: E402
from src.explain import add_reason_codes  # noqa: E402
from src.pipeline import export_predictions  # noqa: E402
from src.ranking import ensure_k_per_store_day, rank_top_k  # noqa: E402
from src.utils import read_json  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=None)
    ap.add_argument("--detector", default=None, help="defaults to the pipeline's primary detector")
    ap.add_argument("--start", default=None)
    ap.add_argument("--end", default=None)
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    cfg = load_config(args.config)
    paths = Paths.from_config(cfg)
    meta = read_json(paths.metadata)
    if not meta or not paths.scored_panel.exists():
        sys.exit("Run scripts/run_pipeline.py first.")
    det = args.detector or meta["primary_detector"]
    fill = bool(cfg["ranking"].get("fill_short_lists", True))
    k = int(cfg["ranking"]["top_k"])
    p = pd.read_parquet(paths.scored_panel)
    if f"score_{det}" not in p.columns:
        sys.exit(f"Detector '{det}' not available. Choose from {meta['detectors']}.")
    if args.start or args.end:
        start = pd.Timestamp(args.start or p["date"].min())
        end = pd.Timestamp(args.end or p["date"].max())
        p = p[(p["date"] >= start) & (p["date"] <= end)]
    else:
        p = p[p["split"] == "test"]
    alerts = rank_top_k(p, det, k, fill_short_lists=fill)
    alerts = ensure_k_per_store_day(
        alerts, p, det, k, p["date"].unique(), p["store_id"].astype(str).unique(),
    )
    alerts = add_reason_codes(alerts)
    out = Path(args.out) if args.out else paths.root / cfg["export"]["path"]
    export_predictions(alerts, cfg, out)
    g = alerts.groupby(["date", "store_id"]).size()
    print(f"Wrote {len(alerts):,} rows ({alerts['date'].nunique()} days, detector={det}) -> {out}")
    print(f"Store-days {len(g)} | short (<{k}) {int((g < k).sum())} | full {int((g == k).sum())}")


if __name__ == "__main__":
    main()
