"""Phase 4 — send (or dry-run) the morning ops digest email.

    py -3.11 scripts/send_ops_digest.py --config configs/real.yaml --to you@example.com --dry-run
    py -3.11 scripts/send_ops_digest.py --config configs/real.yaml --to you@example.com

Does not change ranking / official_score_dev. Requires innovations.ops_notify.enabled
or --force-enable.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd  # noqa: E402

from src.config import Paths, load_config  # noqa: E402
from src.ops_notify import (  # noqa: E402
    build_morning_digest,
    ops_notify_enabled,
    send_morning_digest,
)
from src.utils import write_json  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=None)
    ap.add_argument("--to", required=True, help="Recipient email")
    ap.add_argument("--day", default=None, help="YYYY-MM-DD (default: latest alert date)")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--force-enable", action="store_true", help="Send even if innovations.ops_notify.enabled is false")
    args = ap.parse_args()

    cfg = load_config(args.config)
    if not ops_notify_enabled(cfg) and not args.force_enable:
        sys.exit(
            "ops_notify is disabled (innovations.ops_notify.enabled: false). "
            "Enable in real.yaml or pass --force-enable."
        )
    paths = Paths.from_config(cfg)
    alerts_path = paths.processed / "alerts.parquet"
    supply_path = paths.processed / "supply_alerts.parquet"
    if not alerts_path.exists():
        sys.exit(f"Missing {alerts_path}")
    alerts = pd.read_parquet(alerts_path)
    supply = pd.read_parquet(supply_path) if supply_path.exists() else pd.DataFrame()
    day = pd.Timestamp(args.day) if args.day else pd.to_datetime(alerts["date"]).max()

    sla = {}
    try:
        from src.case_service import CaseStore
        from src.config import resolve

        db = resolve(cfg["app"]["audit_db"])
        sla = CaseStore(db, sla_hours=float((cfg.get("ops") or {}).get("sla_hours", 24))).sla_summary(day)
    except Exception:
        sla = {}

    payload = build_morning_digest(
        day=day,
        alerts=alerts,
        supply=supply,
        case_sla=sla,
        cfg=cfg,
    )
    out = paths.reports / "ops_digest_latest.json"
    write_json(payload, out)
    result = send_morning_digest(
        to_email=args.to,
        payload=payload,
        paths_root=paths.root,
        cfg=cfg,
        dry_run=args.dry_run,
    )
    print(
        json.dumps(
            {
                "payload_summary": {
                    "day": payload["day"],
                    "n_top5": payload["n_top5"],
                    "n_cspi": payload["n_cspi"],
                    "n_sla_overdue": payload["n_sla_overdue"],
                },
                "result": result,
            },
            indent=2,
        )
    )
    print(f"Saved digest snapshot -> {out}")


if __name__ == "__main__":
    main()
