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
    vru_summary = None
    try:
        from src.vru import ClearanceCertificateStore, vru_enabled

        if vru_enabled(cfg):
            vru_summary = ClearanceCertificateStore(resolve(cfg["app"]["audit_db"])).summary(
                alert_date=pd.Timestamp(day).strftime("%Y-%m-%d")
            )
    except Exception:
        vru_summary = None
    count_budget_summary = None
    try:
        from src.count_budget import (
            build_store_day_plan,
            count_budget_cfg,
            count_budget_enabled,
            planned_vs_done,
        )

        if count_budget_enabled(cfg) and len(alerts):
            day_alerts = alerts[pd.to_datetime(alerts["date"]) == pd.Timestamp(day).normalize()]
            if len(day_alerts):
                sid = sorted(day_alerts["store_id"].astype(str).unique())[0]
                cb = count_budget_cfg(cfg)
                plan = build_store_day_plan(
                    day_alerts,
                    store_id=sid,
                    day=day,
                    budget_minutes=float(cb.get("default_budget_minutes", 60)),
                    audits=audits,
                    cfg=cfg,
                )
                pvd = planned_vs_done(plan, audits)
                count_budget_summary = {
                    "n_planned": pvd.get("n_planned"),
                    "n_planned_and_done": pvd.get("n_planned_and_done"),
                    "coverage": pvd.get("coverage"),
                    "count_now_coverage": plan.get("count_now_coverage"),
                    "count_now_done_coverage": pvd.get("count_now_done_coverage"),
                    "minutes_used": plan.get("minutes_used"),
                    "budget_minutes": plan.get("budget_minutes"),
                    "sample_store_id": sid,
                }
    except Exception:
        count_budget_summary = None
    report = measure_innovation_day(
        day=day,
        alerts=alerts,
        supply=supply,
        audits=audits,
        cfg=cfg,
        official_p20=p20,
        vru_summary=vru_summary,
        count_budget_summary=count_budget_summary,
    )
    out = paths.reports / "innovation_metrics.json"
    write_json(report, out)
    print(json.dumps(report, indent=2))
    print(f"Saved -> {out}")
    if p20 is not None:
        print(f"Locked official P@20 (untouched): {p20}")


if __name__ == "__main__":
    main()
