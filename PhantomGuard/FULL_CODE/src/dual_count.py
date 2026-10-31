"""WP2.1 — Dual-count / maker-checker gate for high-value gaps.

Inspection audits stay append-only. High gap ₹ blocks case status `counted`
until a *different* user records a second count or an authorized approver
clears the gate. Theft is never auto-claimed.
"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from src.audit_service import confirmed_gap_rupees

STATUS_PENDING = "pending"
STATUS_DUAL_COUNTED = "dual_counted"
STATUS_APPROVED = "approved"
STATUS_REJECTED = "rejected"
GATE_STATUSES = (STATUS_PENDING, STATUS_DUAL_COUNTED, STATUS_APPROVED, STATUS_REJECTED)

DUAL_SCHEMA = """
CREATE TABLE IF NOT EXISTS dual_count_gates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id INTEGER,
    alert_date TEXT NOT NULL,
    store_id TEXT NOT NULL,
    sku_id TEXT NOT NULL,
    first_audit_id INTEGER NOT NULL,
    first_user_id TEXT NOT NULL,
    first_user_name TEXT,
    gap_rupees REAL NOT NULL,
    threshold_rupees REAL NOT NULL,
    status TEXT NOT NULL,
    second_audit_id INTEGER,
    second_user_id TEXT,
    second_user_name TEXT,
    approver_user_id TEXT,
    approver_role TEXT,
    created_at TEXT NOT NULL,
    resolved_at TEXT,
    note TEXT
);
CREATE INDEX IF NOT EXISTS ix_dual_pending ON dual_count_gates(store_id, status);
CREATE INDEX IF NOT EXISTS ix_dual_sku ON dual_count_gates(alert_date, store_id, sku_id);
"""


class DualCountSelfApprovalError(PermissionError):
    """Same user cannot clear their own high-value gate."""


def _utc_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


def estimate_gap_rupees(on_hand, unit_price, units_found=None, corrected_on_hand=None) -> float | None:
    return confirmed_gap_rupees(on_hand, unit_price, units_found, corrected_on_hand)


def requires_dual_count(gap_rupees: float | None, *, threshold: float) -> bool:
    if gap_rupees is None:
        return False
    try:
        return float(gap_rupees) >= float(threshold) and float(gap_rupees) > 0
    except (TypeError, ValueError):
        return False


class DualCountStore:
    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._conn()) as con:
            con.executescript(DUAL_SCHEMA)
            con.commit()

    def _conn(self) -> sqlite3.Connection:
        con = sqlite3.connect(self.db_path, timeout=30)
        con.row_factory = sqlite3.Row
        try:
            con.execute("PRAGMA journal_mode=WAL")
            con.execute("PRAGMA foreign_keys=ON")
        except sqlite3.Error:
            pass
        return con

    def open_gate(
        self,
        *,
        case_id: int | None,
        alert_date: str,
        store_id: str,
        sku_id: str,
        first_audit_id: int,
        first_user_id: str,
        first_user_name: str,
        gap_rupees: float,
        threshold_rupees: float,
        note: str = "",
    ) -> int:
        with closing(self._conn()) as con:
            cur = con.execute(
                "INSERT INTO dual_count_gates "
                "(case_id, alert_date, store_id, sku_id, first_audit_id, first_user_id, first_user_name, "
                "gap_rupees, threshold_rupees, status, created_at, note) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    case_id,
                    str(alert_date)[:10],
                    str(store_id),
                    str(sku_id),
                    int(first_audit_id),
                    str(first_user_id),
                    (first_user_name or "")[:120],
                    float(gap_rupees),
                    float(threshold_rupees),
                    STATUS_PENDING,
                    _utc_iso(),
                    (note or "")[:500],
                ),
            )
            con.commit()
            return int(cur.lastrowid)

    def pending_for(self, alert_date: str, store_id: str, sku_id: str) -> dict[str, Any] | None:
        with closing(self._conn()) as con:
            row = con.execute(
                "SELECT * FROM dual_count_gates WHERE alert_date=? AND store_id=? AND sku_id=? "
                "AND status=? ORDER BY id DESC LIMIT 1",
                (str(alert_date)[:10], str(store_id), str(sku_id), STATUS_PENDING),
            ).fetchone()
            return dict(row) if row else None

    def list_pending(self, *, store_ids: list[str] | None = None, limit: int = 100) -> list[dict[str, Any]]:
        with closing(self._conn()) as con:
            if store_ids is not None:
                if not store_ids:
                    return []
                ph = ",".join("?" * len(store_ids))
                rows = con.execute(
                    f"SELECT * FROM dual_count_gates WHERE status=? AND store_id IN ({ph}) ORDER BY id DESC LIMIT ?",
                    (STATUS_PENDING, *[str(s) for s in store_ids], int(limit)),
                ).fetchall()
            else:
                rows = con.execute(
                    "SELECT * FROM dual_count_gates WHERE status=? ORDER BY id DESC LIMIT ?",
                    (STATUS_PENDING, int(limit)),
                ).fetchall()
            return [dict(r) for r in rows]

    def record_second_count(
        self,
        gate_id: int,
        *,
        second_audit_id: int,
        second_user_id: str,
        second_user_name: str,
        note: str = "",
    ) -> None:
        with closing(self._conn()) as con:
            row = con.execute("SELECT * FROM dual_count_gates WHERE id=?", (int(gate_id),)).fetchone()
            if row is None:
                raise ValueError("Dual-count gate not found")
            if row["status"] != STATUS_PENDING:
                raise ValueError(f"Gate is already {row['status']}")
            if str(second_user_id) == str(row["first_user_id"]):
                raise DualCountSelfApprovalError(
                    "A second count must be recorded by a different signed-in user "
                    "(maker-checker). You cannot clear your own high-value gate."
                )
            con.execute(
                "UPDATE dual_count_gates SET status=?, second_audit_id=?, second_user_id=?, "
                "second_user_name=?, resolved_at=?, note=COALESCE(?, note) WHERE id=?",
                (
                    STATUS_DUAL_COUNTED,
                    int(second_audit_id),
                    str(second_user_id),
                    (second_user_name or "")[:120],
                    _utc_iso(),
                    (note or "")[:500] or None,
                    int(gate_id),
                ),
            )
            con.commit()

    def approve(
        self,
        gate_id: int,
        *,
        approver_user_id: str,
        approver_role: str,
        note: str = "",
    ) -> None:
        """Manager/LP/Admin override — still blocks self-approval of own first count."""
        with closing(self._conn()) as con:
            row = con.execute("SELECT * FROM dual_count_gates WHERE id=?", (int(gate_id),)).fetchone()
            if row is None:
                raise ValueError("Dual-count gate not found")
            if row["status"] != STATUS_PENDING:
                raise ValueError(f"Gate is already {row['status']}")
            if str(approver_user_id) == str(row["first_user_id"]):
                raise DualCountSelfApprovalError(
                    "You cannot approve your own high-value count. Ask another manager or LP."
                )
            con.execute(
                "UPDATE dual_count_gates SET status=?, approver_user_id=?, approver_role=?, "
                "resolved_at=?, note=COALESCE(?, note) WHERE id=?",
                (
                    STATUS_APPROVED,
                    str(approver_user_id),
                    str(approver_role),
                    _utc_iso(),
                    (note or "")[:500] or None,
                    int(gate_id),
                ),
            )
            con.commit()

    def latest_for(self, alert_date: str, store_id: str, sku_id: str) -> dict[str, Any] | None:
        with closing(self._conn()) as con:
            row = con.execute(
                "SELECT * FROM dual_count_gates WHERE alert_date=? AND store_id=? AND sku_id=? "
                "ORDER BY id DESC LIMIT 1",
                (str(alert_date)[:10], str(store_id), str(sku_id)),
            ).fetchone()
            return dict(row) if row else None

    def _latest(self, alert_date: str, store_id: str, sku_id: str) -> dict[str, Any] | None:
        return self.latest_for(alert_date, store_id, sku_id)

    def may_open_gate(self, alert_date: str, store_id: str, sku_id: str) -> bool:
        """True when there is no pending gate and none already cleared for this alert key."""
        row = self._latest(alert_date, store_id, sku_id)
        if row is None:
            return True
        if row["status"] == STATUS_PENDING:
            return False
        if row["status"] in (STATUS_DUAL_COUNTED, STATUS_APPROVED):
            return False
        return True  # rejected → allow a new gate

    def is_cleared(self, alert_date: str, store_id: str, sku_id: str) -> bool:
        """True when downstream actions (case counted / adjustment) may proceed.

        No gate yet → True (dual-count was not required). Pending → False.
        dual_counted / approved → True. Rejected → True (gate closed; a new gate
        can be opened via may_open_gate — do not forever-block WP2.2).
        """
        row = self._latest(alert_date, store_id, sku_id)
        if row is None:
            return True
        if row["status"] == STATUS_PENDING:
            return False
        return row["status"] in (STATUS_DUAL_COUNTED, STATUS_APPROVED, STATUS_REJECTED)
