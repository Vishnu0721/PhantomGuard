"""Phase 4 — measure EGI on up to N Top-20 alert keys (ops only).

py -3.11 scripts/measure_egi.py --config configs/real.yaml --limit 100
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd  # noqa: E402

from src.config import Paths, load_config, resolve  # noqa: E402
from src.egi.metrics import measure_egi_batch  # noqa: E402
from src.innovation_metrics import load_locked_p20  # noqa: E402
from src.utils import write_json  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=None)
    ap.add_argument("--day", default=None, help="Optional single day filter YYYY-MM-DD")
    ap.add_argument("--limit", type=int, default=100)
    args = ap.parse_args()
    cfg = load_config(args.config)
    paths = Paths.from_config(cfg)
    alerts = pd.read_parquet(paths.processed / "alerts.parquet")
    if args.day:
        day = pd.Timestamp(args.day).normalize()
        alerts = alerts[pd.to_datetime(alerts["date"]) == day]
    else:
        # Prefer latest panel day for a stable demo sample
        day = pd.to_datetime(alerts["date"]).max()
        alerts = alerts[pd.to_datetime(alerts["date"]) == day]

    audits = None
    try:
        from src.audit_service import AuditStore

        audits = AuditStore(resolve(cfg["app"]["audit_db"])).all()
    except Exception:
        audits = None

    p20 = load_locked_p20(paths.reports)
    report = measure_egi_batch(
        alerts,
        cfg=cfg,
        audits=audits,
        limit=int(args.limit),
        official_p20=p20,
    )
    report["sample_day"] = pd.Timestamp(day).strftime("%Y-%m-%d")
    out = paths.reports / "egi_metrics.json"
    write_json(report, out)
    print(json.dumps(report, indent=2))
    print(f"Saved -> {out}")
    if p20 is not None:
        print(f"Locked official P@20 (untouched): {p20}")


if __name__ == "__main__":
    main()
