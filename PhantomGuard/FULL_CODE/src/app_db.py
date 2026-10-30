"""WP3.2 — App DB backend helper (SQLite default; optional Postgres URL).

SQLite remains the supported default for TalentAP / local pilot.
Postgres is opt-in via `ops.database_url` or `PHANTOMGUARD_DATABASE_URL`.
Stores (CaseStore, AuditStore, …) still open SQLite paths today; this module
provides backup/retention + a connection probe so multi-store concurrency work
can land without rewriting every store at once.
"""
from __future__ import annotations

import shutil
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .config import env


def database_url(cfg: dict | None = None) -> str | None:
    """Return Postgres URL when configured; else None (use SQLite files)."""
    if cfg:
        ops = cfg.get("ops") or {}
        url = (ops.get("database_url") or "").strip()
        if url:
            return url
    return (env("PHANTOMGUARD_DATABASE_URL") or "").strip() or None


def backend_kind(cfg: dict | None = None) -> str:
    return "postgres" if database_url(cfg) else "sqlite"


def probe_postgres(url: str, *, timeout_s: float = 5.0) -> dict[str, Any]:
    """Optional connectivity check. Requires psycopg[binary] installed separately."""
    try:
        import psycopg  # type: ignore
    except ImportError:
        return {
            "ok": False,
            "error": "psycopg not installed. pip install 'psycopg[binary]' for Postgres option.",
        }
    try:
        with psycopg.connect(url, connect_timeout=int(timeout_s)) as con:
            con.execute("SELECT 1")
        return {"ok": True, "backend": "postgres"}
    except Exception as exc:
        return {"ok": False, "error": str(exc)[:300]}


def backup_sqlite(
    db_path: str | Path,
    *,
    backup_dir: str | Path,
    keep: int = 14,
) -> dict[str, Any]:
    """Copy SQLite file with UTC timestamp; prune older than `keep` newest backups."""
    src = Path(db_path)
    out_dir = Path(backup_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    if not src.exists():
        return {"ok": False, "error": f"missing {src}"}
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    dest = out_dir / f"{src.stem}_{stamp}{src.suffix}"
    # Consistent snapshot via SQLite backup API when possible.
    try:
        with closing(sqlite3.connect(src)) as src_con, closing(sqlite3.connect(dest)) as dst_con:
            src_con.backup(dst_con)
    except sqlite3.Error:
        shutil.copy2(src, dest)
    # Retention
    pattern = f"{src.stem}_*{src.suffix}"
    existing = sorted(out_dir.glob(pattern), key=lambda p: p.stat().st_mtime, reverse=True)
    removed = 0
    for old in existing[max(int(keep), 1):]:
        try:
            old.unlink()
            removed += 1
        except OSError:
            pass
    return {
        "ok": True,
        "backup": str(dest),
        "kept": min(len(existing), max(int(keep), 1)),
        "removed": removed,
    }


def retention_report(backup_dir: str | Path, *, max_age_days: int = 30) -> dict[str, Any]:
    d = Path(backup_dir)
    if not d.exists():
        return {"available": False, "n_files": 0}
    cutoff = datetime.now(timezone.utc) - timedelta(days=int(max_age_days))
    files = list(d.glob("*.db")) + list(d.glob("*.sqlite"))
    stale = [
        str(p) for p in files
        if datetime.fromtimestamp(p.stat().st_mtime, tz=timezone.utc) < cutoff
    ]
    return {
        "available": True,
        "n_files": len(files),
        "stale_older_than_days": int(max_age_days),
        "n_stale": len(stale),
    }
