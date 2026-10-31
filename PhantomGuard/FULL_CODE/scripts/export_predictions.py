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

from src.anomaly_detection import apply_hybrid_weight, resolve_hybrid_weight  # noqa: E402
from src.config import Paths, load_config  # noqa: E402
from src.explain import add_reason_codes  # noqa: E402
from src.pipeline import export_predictions  # noqa: E402
from src.protected_shortlist import maybe_apply_protected_shortlist  # noqa: E402
from src.ranking import ensure_k_per_store_day, rank_top_k  # noqa: E402
from src.utils import read_json  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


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
    list_prio = (cfg.get("ranking") or {}).get("list_priority")
    list_strata = (cfg.get("ranking") or {}).get("list_strata")
    hybrid_w = resolve_hybrid_weight(cfg, meta)
    if det == "hybrid" and "risk_supervised" in p.columns and "risk_statistical" in p.columns:
        p = apply_hybrid_weight(p, hybrid_w)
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
    alerts, gate = maybe_apply_protected_shortlist(alerts, cfg, root=ROOT)
    if gate is not None:
        print(
            f"Protected shortlist applied (Top-{int((cfg.get('ranking') or {}).get('protected_shortlist', {}).get('protect_k', 8))} gate pass)."
        )
    alerts = add_reason_codes(alerts)
    # WP1.1 — TalentAP-safe default: quarantine does NOT change submission rows.
    if bool((cfg.get("ranking") or {}).get("quarantine_affects_submission")):
        from src.quarantine import actionable_alerts, tag_alert_lanes

        alerts = actionable_alerts(tag_alert_lanes(alerts))
        print("NOTE: quarantine_affects_submission=true — quarantined rows excluded from export.")
    out = Path(args.out) if args.out else paths.root / cfg["export"]["path"]
    export_predictions(alerts, cfg, out)
    g = alerts.groupby(["date", "store_id"]).size()
    print(f"Wrote {len(alerts):,} rows ({alerts['date'].nunique()} days, detector={det}) -> {out}")
    print(f"Store-days {len(g)} | short (<{k}) {int((g < k).sum())} | full {int((g == k).sum())}")


if __name__ == "__main__":
    main()
