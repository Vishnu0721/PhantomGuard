"""WP2.3 — Recurrence escalation playbook.

If a store×SKU has ≥ N confirmed empty/damage outcomes inside a window,
open an escalation event and mark the related case `escalated`.
No automatic email/SMS — human must acknowledge.
"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd

from src.audit_service import CONFIRMED

DEFAULT_MIN_CONFIRMED = 2
DEFAULT_WINDOW_DAYS = 14

ESCALATION_SCHEMA = """
CREATE TABLE IF NOT EXISTS escalation_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id INTEGER,
    store_id TEXT NOT NULL,
    sku_id TEXT NOT NULL,
    trigger TEXT NOT NULL,
    n_confirmed INTEGER NOT NULL,
    window_days INTEGER NOT NULL,
    template TEXT NOT NULL,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    acknowledged_by_user_id TEXT,
    acknowledged_by_role TEXT,
    acknowledged_at TEXT,
    acknowledge_note TEXT
);
CREATE INDEX IF NOT EXISTS ix_esc_open ON escalation_events(status, store_id);
CREATE INDEX IF NOT EXISTS ix_esc_sku ON escalation_events(store_id, sku_id, status);
"""

STATUS_OPEN = "open"
STATUS_ACKNOWLEDGED = "acknowledged"

ESCALATION_TEMPLATE = (
    "Recurring confirmed shortage: {n_confirmed} confirmed empty/damage outcomes "
    "for this store×SKU within {window_days} days. Escalate to LP / senior review "
    "before external notify. Do not auto-claim theft."
)


def _utc_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


def count_confirmed_in_window(
    audits: pd.DataFrame,
    *,
    store_id: str,
    sku_id: str,
    as_of: pd.Timestamp | str,
    window_days: int = DEFAULT_WINDOW_DAYS,
) -> int:
    if audits is None or audits.empty:
        return 0
    df = audits.copy()
    df["store_id"] = df["store_id"].astype(str)
    df["sku_id"] = df["sku_id"].astype(str)
    df["alert_date"] = pd.to_datetime(df["alert_date"], errors="coerce")
    end = pd.Timestamp(as_of).normalize()
    start = end - pd.Timedelta(days=int(window_days))
    mask = (
        (df["store_id"] == str(store_id))
        & (df["sku_id"] == str(sku_id))
        & (df["outcome"].astype(str).isin(CONFIRMED))
        & (df["alert_date"] >= start)
        & (df["alert_date"] <= end)
    )
    return int(mask.sum())


def should_escalate(
    audits: pd.DataFrame,
    *,
    store_id: str,
    sku_id: str,
    as_of: pd.Timestamp | str,
    min_confirmed: int = DEFAULT_MIN_CONFIRMED,
    window_days: int = DEFAULT_WINDOW_DAYS,
) -> tuple[bool, int]:
    n = count_confirmed_in_window(
        audits,
        store_id=store_id,
        sku_id=sku_id,
        as_of=as_of,
        window_days=window_days,
    )
    return n >= int(min_confirmed), n


class EscalationStore:
    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._conn()) as con:
            con.executescript(ESCALATION_SCHEMA)
            con.commit()

    def _conn(self) -> sqlite3.Connection:
        con = sqlite3.connect(self.db_path, timeout=30)
        con.row_factory = sqlite3.Row
        try:
            con.execute("PRAGMA journal_mode=WAL")
        except sqlite3.Error:
            pass
        return con

    def open_if_needed(
        self,
        *,
        case_id: int | None,
        store_id: str,
        sku_id: str,
        n_confirmed: int,
        window_days: int = DEFAULT_WINDOW_DAYS,
    ) -> int | None:
        """Idempotent open escalation for store×SKU. Returns id or None if already open."""
        template = ESCALATION_TEMPLATE.format(
            n_confirmed=int(n_confirmed),
            window_days=int(window_days),
        )
        with closing(self._conn()) as con:
            existing = con.execute(
                "SELECT id FROM escalation_events WHERE store_id=? AND sku_id=? AND status=?",
                (str(store_id), str(sku_id), STATUS_OPEN),
            ).fetchone()
            if existing:
                return None
            cur = con.execute(
                "INSERT INTO escalation_events "
                "(case_id, store_id, sku_id, trigger, n_confirmed, window_days, template, status, created_at) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    case_id,
                    str(store_id),
                    str(sku_id),
                    "recurrence_confirmed",
                    int(n_confirmed),
                    int(window_days),
                    template,
                    STATUS_OPEN,
                    _utc_iso(),
                ),
            )
            con.commit()
            return int(cur.lastrowid)

    def list_open(self, *, store_ids: list[str] | None = None, limit: int = 100) -> list[dict[str, Any]]:
        with closing(self._conn()) as con:
            if store_ids is not None:
                if not store_ids:
                    return []
                ph = ",".join("?" * len(store_ids))
                rows = con.execute(
                    f"SELECT * FROM escalation_events WHERE status=? AND store_id IN ({ph}) ORDER BY id DESC LIMIT ?",
                    (STATUS_OPEN, *[str(s) for s in store_ids], int(limit)),
                ).fetchall()
            else:
                rows = con.execute(
                    "SELECT * FROM escalation_events WHERE status=? ORDER BY id DESC LIMIT ?",
                    (STATUS_OPEN, int(limit)),
                ).fetchall()
            return [dict(r) for r in rows]

    def acknowledge(
        self,
        event_id: int,
        *,
        actor_user_id: str,
        actor_role: str,
        note: str = "",
    ) -> None:
        with closing(self._conn()) as con:
            row = con.execute(
                "SELECT status FROM escalation_events WHERE id=?",
                (int(event_id),),
            ).fetchone()
            if row is None:
                raise ValueError("Escalation not found")
            if row["status"] != STATUS_OPEN:
                raise ValueError("Escalation already acknowledged")
            con.execute(
                "UPDATE escalation_events SET status=?, acknowledged_by_user_id=?, "
                "acknowledged_by_role=?, acknowledged_at=?, acknowledge_note=? WHERE id=?",
                (
                    STATUS_ACKNOWLEDGED,
                    str(actor_user_id),
                    str(actor_role),
                    _utc_iso(),
                    (note or "")[:500],
                    int(event_id),
                ),
            )
            con.commit()
