"""Phase 5 — write innovation metrics for a business day (read-only).

py -3.11 scripts/measure_innovations.py --config configs/real.yaml
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd  # noqa: E402

from src.config import Paths, load_config, resolve  # noqa: E402
from src.innovation_metrics import load_locked_p20, measure_innovation_day  # noqa: E402
from src.utils import write_json  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=None)
    ap.add_argument("--day", default=None)
    args = ap.parse_args()
    cfg = load_config(args.config)
    paths = Paths.from_config(cfg)
    alerts = pd.read_parquet(paths.processed / "alerts.parquet")
    supply_p = paths.processed / "supply_alerts.parquet"
    supply = pd.read_parquet(supply_p) if supply_p.exists() else pd.DataFrame()
    day = pd.Timestamp(args.day) if args.day else pd.to_datetime(alerts["date"]).max()
    audits = None
    try:
        from src.audit_service import AuditStore

        audits = AuditStore(resolve(cfg["app"]["audit_db"])).all()
    except Exception:
        audits = None
    p20 = load_locked_p20(paths.reports)
    report = measure_innovation_day(
        day=day,
        alerts=alerts,
        supply=supply,
        audits=audits,
        cfg=cfg,
        official_p20=p20,
    )
    out = paths.reports / "innovation_metrics.json"
    write_json(report, out)
    print(json.dumps(report, indent=2))
    print(f"Saved -> {out}")
    if p20 is not None:
        print(f"Locked official P@20 (untouched): {p20}")


if __name__ == "__main__":
    main()
