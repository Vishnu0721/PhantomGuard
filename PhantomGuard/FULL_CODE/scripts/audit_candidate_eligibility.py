"""Phase 3A — How many public-dev truth positives sit outside Top-20 / outside candidates?

py -3.11 scripts/audit_candidate_eligibility.py --config configs/real.yaml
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


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=None)
    ap.add_argument("--start", default="2026-06-04")
    ap.add_argument("--end", default="2026-09-02")
    args = ap.parse_args()
    cfg = load_config(args.config)
    paths = Paths.from_config(cfg)
    truth_path = resolve(Path(cfg["dataset"]["base_dir"]) / "dev_truth.csv")
    if not truth_path or not truth_path.exists():
        print("dev_truth.csv missing", file=sys.stderr)
        return 2
    truth = pd.read_csv(truth_path)
    truth["date"] = pd.to_datetime(truth["date"])
    truth["store_id"] = truth["store_id"].astype(str)
    truth["sku_id"] = truth["sku_id"].astype(str)
    start, end = pd.Timestamp(args.start), pd.Timestamp(args.end)
    truth = truth[(truth["date"] >= start) & (truth["date"] <= end)]

    panel = pd.read_parquet(paths.scored_panel)
    panel["date"] = pd.to_datetime(panel["date"])
    panel["store_id"] = panel["store_id"].astype(str)
    panel["sku_id"] = panel["sku_id"].astype(str)
    panel = panel[(panel["date"] >= start) & (panel["date"] <= end)]

    alerts_path = paths.processed / "alerts.parquet"
    alerts = pd.read_parquet(alerts_path) if alerts_path.exists() else None
    if alerts is not None:
        alerts["date"] = pd.to_datetime(alerts["date"])
        alerts["store_id"] = alerts["store_id"].astype(str)
        alerts["sku_id"] = alerts["sku_id"].astype(str)
        alerts = alerts[(alerts["date"] >= start) & (alerts["date"] <= end)]

    tkey = set(zip(truth["date"], truth["store_id"], truth["sku_id"], strict=False))
    p = panel.merge(
        truth[["date", "store_id", "sku_id"]].assign(is_truth=1),
        on=["date", "store_id", "sku_id"],
        how="right",
    )
    n_truth = len(truth)
    int(p["date"].notna().sum()) if "candidate" in p.columns else 0
    # right merge keeps truth rows; candidate may be NaN if missing from panel
    if "candidate" not in panel.columns:
        print("scored_panel missing candidate", file=sys.stderr)
        return 2
    joined = truth.merge(
        panel[
            ["date", "store_id", "sku_id", "candidate", "eligible"]
            + [c for c in panel.columns if c.startswith("score_") or c.startswith("risk_")][:4]
        ],
        on=["date", "store_id", "sku_id"],
        how="left",
        suffixes=("", "_p"),
    )
    n_in_panel = int(joined["candidate"].notna().sum())
    n_candidate = int(joined["candidate"].fillna(False).astype(bool).sum())
    n_eligible = int(joined["eligible"].fillna(False).astype(bool).sum()) if "eligible" in joined.columns else None

    in_top20 = 0
    if alerts is not None and "rank" in alerts.columns:
        a = alerts.copy()
        a["_k"] = list(zip(a["date"], a["store_id"], a["sku_id"], strict=False))
        top20 = set(a.loc[a["rank"] <= 20, "_k"])
        set(a.loc[(a["rank"] > 20) & (a["rank"] <= 40), "_k"])
        # ranks only exist for alerted rows; rebuild from panel ranking approx via alerts file only
        in_top20 = sum(1 for k in tkey if k in top20)
        # For 21-40 we need a deeper list — use scored panel hybrid score rank if available
    # Rank all candidates per store-day by risk_hybrid / score_hybrid
    score_col = (
        "risk_hybrid"
        if "risk_hybrid" in panel.columns
        else ("score_hybrid" if "score_hybrid" in panel.columns else None)
    )
    deeper = {"in_top20": in_top20, "in_21_40": None, "in_41_100": None, "beyond_100_or_uncand": None}
    if score_col:
        cand = panel[panel["candidate"].fillna(False)].copy()
        cand["_score"] = pd.to_numeric(cand[score_col], errors="coerce")
        cand["rr"] = cand.groupby(["date", "store_id"])["_score"].rank(ascending=False, method="first")
        cmap = {(r.date, r.store_id, r.sku_id): int(r.rr) for r in cand.itertuples()}
        ranks = [cmap.get(k) for k in tkey]
        deeper = {
            "in_top20": sum(1 for r in ranks if r is not None and r <= 20),
            "in_21_40": sum(1 for r in ranks if r is not None and 21 <= r <= 40),
            "in_41_100": sum(1 for r in ranks if r is not None and 41 <= r <= 100),
            "candidate_beyond_100": sum(1 for r in ranks if r is not None and r > 100),
            "not_in_candidate_pool": sum(1 for r in ranks if r is None),
        }

    report = {
        "window": {"start": args.start, "end": args.end},
        "n_truth_rows": n_truth,
        "n_truth_joined_panel": n_in_panel,
        "n_truth_eligible": n_eligible,
        "n_truth_candidate": n_candidate,
        "rank_buckets_among_candidates": deeper,
        "hits_needed_for_p20_0.60": int(round(0.60 * 1183 * 20)),
        "note": (
            "If not_in_candidate_pool is large, eligibility is the bottleneck. "
            "If in_41_100 is large, ranking depth / model separation is the bottleneck."
        ),
    }
    out = paths.reports / "candidate_eligibility_audit.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    print(f"Wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
