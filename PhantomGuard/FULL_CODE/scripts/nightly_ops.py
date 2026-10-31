"""WP0.5 + WP3.2/3.4 — nightly ops contract (freshness, case sync, backups, error budget).

Does NOT retrain models unless --full-pipeline is passed.
Default: health snapshot + case sync + optional SQLite backup.

  py -3.11 scripts/nightly_ops.py --config configs/real.yaml

Schedule with Windows Task Scheduler / cron before store open.
Never writes submission as a side effect of auth/login.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import pandas as pd  # noqa: E402

from src.app_db import backend_kind, backup_sqlite, database_url, probe_postgres  # noqa: E402
from src.case_service import CaseStore  # noqa: E402
from src.config import Paths, load_config, resolve  # noqa: E402
from src.ops_monitor import build_health_snapshot  # noqa: E402
from src.utils import write_json  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", default=None)
    parser.add_argument(
        "--full-pipeline",
        action="store_true",
        help="Run scripts/run_pipeline.py (heavy). Default is light health + case sync.",
    )
    parser.add_argument(
        "--inference-only", action="store_true", help="Run pipeline with --inference-only when doing --full-pipeline."
    )
    parser.add_argument("--skip-backup", action="store_true", help="Skip SQLite backup (WP3.2).")
    args = parser.parse_args()
    cfg = load_config(args.config)
    paths = Paths.from_config(cfg)
    ops = cfg.get("ops") or {}
    sla_hours = float(ops.get("sla_hours", 24))
    steps: list = []
    case_sync_error = None
    sla: dict = {}

    if args.full_pipeline:
        import subprocess

        cmd = [
            sys.executable,
            str(ROOT / "scripts" / "run_pipeline.py"),
            "--config",
            str(cfg.get("_path") or "configs/real.yaml"),
        ]
        if args.inference_only:
            cmd.append("--inference-only")
        steps.append({"run_pipeline": " ".join(cmd)})
        proc = subprocess.run(cmd, cwd=str(ROOT))
        if proc.returncode != 0:
            case_sync_error = f"run_pipeline exited {proc.returncode}"

    # WP3.2 — optional Postgres probe (informational; stores still use SQLite paths).
    url = database_url(cfg)
    if url:
        probe = probe_postgres(url)
        steps.append({"postgres_probe": probe})
        if not probe.get("ok"):
            # Soft warning — do not fail the night solely because optional PG is down.
            steps.append({"postgres_note": "SQLite remains active; fix PHANTOMGUARD_DATABASE_URL when ready."})

    alerts_path = paths.processed / "alerts.parquet"
    if alerts_path.exists():
        try:
            alerts = pd.read_parquet(alerts_path)
            alerts["date"] = pd.to_datetime(alerts["date"])
            day = alerts["date"].max()
            case_store = CaseStore(resolve(cfg["app"]["audit_db"]), sla_hours=sla_hours)
            n = case_store.sync_from_alerts(alerts, day=day)
            steps.append({"case_sync": {"day": str(day)[:10], "upserted": n}})
            sla = case_store.sla_summary(day)
        except Exception as exc:
            case_sync_error = f"case_sync failed: {exc}"

    # WP3.2 — SQLite backup + retention (default on).
    if not args.skip_backup:
        keep = int(ops.get("backup_keep", 14))
        backup_dir = resolve(ops.get("backup_dir") or str(paths.app / "backups"))
        for key in ("audit_db", "auth_db"):
            dbp = resolve((cfg.get("app") or {}).get(key))
            if dbp and Path(dbp).exists():
                result = backup_sqlite(dbp, backup_dir=backup_dir, keep=keep)
                steps.append({f"backup_{key}": result})

    health = build_health_snapshot(
        alerts_path=alerts_path,
        panel_path=paths.scored_panel if paths.scored_panel.exists() else None,
        sla_hours=sla_hours,
        sla_summary=sla,
        case_sync_error=case_sync_error,
        steps=steps,
        extra={"db_backend": backend_kind(cfg)},
    )
    if case_sync_error and "run_pipeline" in (case_sync_error or ""):
        health["ok"] = False

    out = paths.reports / "ops_health.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    write_json(out, health)
    print(json.dumps(health, indent=2))
    return 0 if health["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
