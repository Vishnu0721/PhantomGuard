"""SQLite store for CSPI investigation review status (ops only — not ML)."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

STATUS_OPEN = "open"
STATUS_REVIEWED = "reviewed"
STATUS_CLOSED = "closed"
STATUSES = (STATUS_OPEN, STATUS_REVIEWED, STATUS_CLOSED)

# Phase 3 — close reasons drive adaptive local advice (still advisory only).
CLOSE_PROMO_MASTER = "promo_or_master_data"
CLOSE_INVENTORY_SYNC = "inventory_sync"
CLOSE_LOCAL_SHRINK = "local_shrink_cluster"
CLOSE_OTHER = "other"
CLOSE_REASONS = (CLOSE_PROMO_MASTER, CLOSE_INVENTORY_SYNC, CLOSE_LOCAL_SHRINK, CLOSE_OTHER)
CLOSE_REASON_LABELS = {
    CLOSE_PROMO_MASTER: "Promo / master-data (suppress local repeats)",
    CLOSE_INVENTORY_SYNC: "Inventory sync suspect (suppress local repeats)",
    CLOSE_LOCAL_SHRINK: "Local shrink cluster (re-enable store walks)",
    CLOSE_OTHER: "Other / unknown",
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS cspi_cases (
    cspi_id TEXT PRIMARY KEY,
    alert_date TEXT NOT NULL,
    sku_id TEXT NOT NULL,
    product_name TEXT,
    n_stores INTEGER,
    peer_ratio_7 REAL,
    hypotheses TEXT,
    status TEXT NOT NULL,
    note TEXT,
    close_reason TEXT,
    updated_at TEXT NOT NULL,
    updated_by TEXT
);
CREATE INDEX IF NOT EXISTS ix_cspi_date ON cspi_cases(alert_date);
CREATE INDEX IF NOT EXISTS ix_cspi_status ON cspi_cases(status);
"""


def _utc_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


class CspiStore:
    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._conn()) as con:
            con.executescript(SCHEMA)
            # Phase 3 migration: close_reason on older DBs
            cols = {r[1] for r in con.execute("PRAGMA table_info(cspi_cases)").fetchall()}
            if "close_reason" not in cols:
                con.execute("ALTER TABLE cspi_cases ADD COLUMN close_reason TEXT")
            con.commit()

    def _conn(self) -> sqlite3.Connection:
        con = sqlite3.connect(self.db_path, timeout=30)
        con.row_factory = sqlite3.Row
        try:
            con.execute("PRAGMA journal_mode=WAL")
        except sqlite3.Error:
            pass
        return con

    def upsert_open(
        self,
        *,
        cspi_id: str,
        alert_date: str,
        sku_id: str,
        product_name: str = "",
        n_stores: int = 0,
        peer_ratio_7: float | None = None,
        hypotheses: str = "",
    ) -> None:
        with closing(self._conn()) as con:
            row = con.execute("SELECT status FROM cspi_cases WHERE cspi_id = ?", (cspi_id,)).fetchone()
            if row:
                con.execute(
                    "UPDATE cspi_cases SET product_name=?, n_stores=?, peer_ratio_7=?, hypotheses=?, "
                    "updated_at=? WHERE cspi_id=?",
                    (product_name, int(n_stores), peer_ratio_7, hypotheses, _utc_iso(), cspi_id),
                )
            else:
                con.execute(
                    "INSERT INTO cspi_cases (cspi_id, alert_date, sku_id, product_name, n_stores, "
                    "peer_ratio_7, hypotheses, status, note, updated_at, updated_by) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        cspi_id,
                        str(alert_date)[:10],
                        str(sku_id),
                        product_name,
                        int(n_stores),
                        peer_ratio_7,
                        hypotheses,
                        STATUS_OPEN,
                        "",
                        _utc_iso(),
                        None,
                    ),
                )
            con.commit()

    def set_status(
        self,
        cspi_id: str,
        status: str,
        *,
        note: str = "",
        updated_by: str | None = None,
        close_reason: str | None = None,
    ) -> None:
        if status not in STATUSES:
            raise ValueError(f"invalid CSPI status: {status}")
        if close_reason is not None and close_reason not in CLOSE_REASONS:
            raise ValueError(f"invalid CSPI close_reason: {close_reason}")
        with closing(self._conn()) as con:
            if status == STATUS_CLOSED:
                reason = close_reason or CLOSE_OTHER
                con.execute(
                    "UPDATE cspi_cases SET status=?, note=?, close_reason=?, updated_at=?, updated_by=? "
                    "WHERE cspi_id=?",
                    (status, note or "", reason, _utc_iso(), updated_by, cspi_id),
                )
            elif status == STATUS_OPEN:
                con.execute(
                    "UPDATE cspi_cases SET status=?, note=?, close_reason=NULL, updated_at=?, updated_by=? "
                    "WHERE cspi_id=?",
                    (status, note or "", _utc_iso(), updated_by, cspi_id),
                )
            else:
                con.execute(
                    "UPDATE cspi_cases SET status=?, note=?, updated_at=?, updated_by=? WHERE cspi_id=?",
                    (status, note or "", _utc_iso(), updated_by, cspi_id),
                )
            con.commit()

    def get(self, cspi_id: str) -> dict[str, Any] | None:
        with closing(self._conn()) as con:
            row = con.execute("SELECT * FROM cspi_cases WHERE cspi_id = ?", (cspi_id,)).fetchone()
            return dict(row) if row else None

    def statuses_for_date(self, alert_date: str) -> dict[str, str]:
        with closing(self._conn()) as con:
            rows = con.execute(
                "SELECT cspi_id, status FROM cspi_cases WHERE alert_date = ?",
                (str(alert_date)[:10],),
            ).fetchall()
        return {str(r["cspi_id"]): str(r["status"]) for r in rows}

    def sku_policy_for_date(self, alert_date: str) -> dict[str, dict[str, str]]:
        """Map sku_id → {status, close_reason} for adaptive Phase 3 wiring."""
        with closing(self._conn()) as con:
            rows = con.execute(
                "SELECT sku_id, status, close_reason FROM cspi_cases WHERE alert_date = ?",
                (str(alert_date)[:10],),
            ).fetchall()
        out: dict[str, dict[str, str]] = {}
        for r in rows:
            out[str(r["sku_id"])] = {
                "status": str(r["status"] or STATUS_OPEN),
                "close_reason": str(r["close_reason"] or ""),
            }
        return out
