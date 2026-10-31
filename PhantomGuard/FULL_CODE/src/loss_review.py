"""Loss / shrink investigation reviews (Phase 0).

Append-only decisions on top of inspection audits. Never mutates `audits` rows.
Self-approval is blocked when the reviewer is the same account that recorded
the escalated inspection.
"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

DECISIONS = ("approve", "reject", "needs_more_info")
DECISION_LABELS = {
    "approve": "Approve investigation",
    "reject": "Reject / not loss",
    "needs_more_info": "Needs more information",
}

LOSS_SCHEMA = """
CREATE TABLE IF NOT EXISTS loss_reviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    audit_id INTEGER NOT NULL,
    alert_date TEXT NOT NULL,
    store_id TEXT NOT NULL,
    sku_id TEXT NOT NULL,
    decision TEXT NOT NULL,
    reason TEXT NOT NULL,
    reviewer_user_id TEXT NOT NULL,
    reviewer_role TEXT NOT NULL,
    reviewer_name TEXT,
    prior_inspector_user_id TEXT,
    prior_inspector_name TEXT
);
CREATE INDEX IF NOT EXISTS ix_loss_reviews_audit ON loss_reviews(audit_id);
CREATE INDEX IF NOT EXISTS ix_loss_reviews_store ON loss_reviews(store_id, alert_date);
"""


class SelfApprovalError(PermissionError):
    """Raised when a user tries to approve their own escalated case."""


def _utc_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


class LossReviewStore:
    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._conn()) as con:
            con.executescript(LOSS_SCHEMA)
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

    def record(
        self,
        *,
        audit_id: int,
        alert_date: str,
        store_id: str,
        sku_id: str,
        decision: str,
        reason: str,
        reviewer_user_id: str,
        reviewer_role: str,
        reviewer_name: str = "",
        prior_inspector_user_id: str | None = None,
        prior_inspector_name: str | None = None,
    ) -> int:
        if decision not in DECISIONS:
            raise ValueError(f"Unknown decision '{decision}'")
        reason = (reason or "").strip()
        if len(reason) < 3:
            raise ValueError("A review reason is required.")
        # Block self-approval of escalated investigations.
        if prior_inspector_user_id and str(prior_inspector_user_id) == str(reviewer_user_id):
            raise SelfApprovalError("You cannot approve or reject a loss investigation you escalated yourself.")
        with closing(self._conn()) as con:
            cur = con.execute(
                "INSERT INTO loss_reviews "
                "(created_at, audit_id, alert_date, store_id, sku_id, decision, reason, "
                "reviewer_user_id, reviewer_role, reviewer_name, prior_inspector_user_id, "
                "prior_inspector_name) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    _utc_iso(),
                    int(audit_id),
                    str(alert_date)[:10],
                    str(store_id),
                    str(sku_id),
                    decision,
                    reason[:1000],
                    reviewer_user_id,
                    reviewer_role,
                    (reviewer_name or "")[:120],
                    prior_inspector_user_id,
                    (prior_inspector_name or "")[:120] if prior_inspector_name else None,
                ),
            )
            con.commit()
            return int(cur.lastrowid)

    def latest_for_audit(self, audit_id: int) -> dict[str, Any] | None:
        with closing(self._conn()) as con:
            row = con.execute(
                "SELECT * FROM loss_reviews WHERE audit_id = ? ORDER BY id DESC LIMIT 1",
                (int(audit_id),),
            ).fetchone()
            return dict(row) if row else None

    def for_store(
        self,
        store_id: str | None = None,
        *,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        with closing(self._conn()) as con:
            if store_id:
                rows = con.execute(
                    "SELECT * FROM loss_reviews WHERE store_id = ? ORDER BY id DESC LIMIT ?",
                    (str(store_id), int(limit)),
                ).fetchall()
            else:
                rows = con.execute(
                    "SELECT * FROM loss_reviews ORDER BY id DESC LIMIT ?",
                    (int(limit),),
                ).fetchall()
            return [dict(r) for r in rows]
