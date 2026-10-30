"""WP3.4 — Ops monitoring helpers (health, stale scores, error budget).

Used by nightly_ops and optional REST /health. Never mutates ranking outputs.
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .utils import read_json


def _age_hours(path: Path) -> float | None:
    if not path.exists():
        return None
    mtime = datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc)
    return (datetime.now(timezone.utc) - mtime).total_seconds() / 3600.0


def error_budget(
    *,
    stale: bool,
    missing_alerts: bool,
    case_sync_ok: bool,
    sla_overdue: int,
    sla_open: int,
    overdue_budget_share: float = 0.25,
) -> dict[str, Any]:
    """Simple reliability budget: burn when stale/missing/sync-fail or overdue share high."""
    burns: list[str] = []
    if missing_alerts:
        burns.append("missing_alerts")
    if stale:
        burns.append("stale_scores")
    if not case_sync_ok:
        burns.append("case_sync_failed")
    overdue_share = (sla_overdue / sla_open) if sla_open else 0.0
    if sla_open and overdue_share > float(overdue_budget_share):
        burns.append("sla_overdue_share")
    remaining = max(0.0, 1.0 - 0.35 * len(burns))
    return {
        "burns": burns,
        "overdue_share": round(overdue_share, 4),
        "budget_remaining": round(remaining, 3),
        "ok": len(burns) == 0,
    }


def build_health_snapshot(
    *,
    alerts_path: Path,
    panel_path: Path | None,
    sla_hours: float,
    sla_summary: dict[str, Any] | None = None,
    case_sync_error: str | None = None,
    steps: list | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    now = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    age = _age_hours(alerts_path)
    missing = not alerts_path.exists()
    stale = bool(missing or (age is not None and age > max(float(sla_hours) * 1.5, 36)))
    sla = sla_summary or {}
    overdue = int(sla.get("overdue") or sla.get("n_overdue") or 0)
    open_n = int(sla.get("open") or sla.get("n_open") or 0)
    budget = error_budget(
        stale=stale,
        missing_alerts=missing,
        case_sync_ok=case_sync_error is None,
        sla_overdue=overdue,
        sla_open=open_n or overdue,
    )
    health: dict[str, Any] = {
        "ok": budget["ok"] and case_sync_error is None and not missing,
        "stale": stale,
        "generated_at": now,
        "sla_hours": float(sla_hours),
        "alerts_age_hours": None if age is None else round(age, 2),
        "panel_age_hours": (
            None if panel_path is None or _age_hours(panel_path) is None
            else round(float(_age_hours(panel_path)), 2)  # type: ignore[arg-type]
        ),
        "sla": sla,
        "error_budget": budget,
        "steps": steps or [],
        "errors": [],
    }
    if missing:
        health["errors"].append(f"Missing alerts: {alerts_path}")
    if stale and not missing:
        health["errors"].append("alerts.parquet older than freshness threshold")
    if case_sync_error:
        health["errors"].append(case_sync_error)
    if extra:
        health.update(extra)
    return health


def load_ops_health(path: Path) -> dict[str, Any]:
    return read_json(path, default={}) or {}
