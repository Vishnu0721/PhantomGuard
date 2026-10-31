"""Shelf-check cases (Phase 0 WP0.3) — owned tasks derived from daily alerts.

Lives in the operational audit SQLite file as new tables. Never modifies
`audits` history rows or the ML ranking / submission path.
"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pandas as pd

STATUS_OPEN = "open"
STATUS_ASSIGNED = "assigned"
STATUS_IN_PROGRESS = "in_progress"
STATUS_AWAITING_DUAL_COUNT = "awaiting_dual_count"  # WP2.1
STATUS_COUNTED = "counted"
STATUS_CLOSED = "closed"
STATUS_FOLLOW_UP = "follow_up"
STATUS_ESCALATED = "escalated"  # WP2.3
STATUSES = (
    STATUS_OPEN,
    STATUS_ASSIGNED,
    STATUS_IN_PROGRESS,
    STATUS_AWAITING_DUAL_COUNT,
    STATUS_COUNTED,
    STATUS_CLOSED,
    STATUS_FOLLOW_UP,
    STATUS_ESCALATED,
)

CASE_SCHEMA = """
CREATE TABLE IF NOT EXISTS cases (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    alert_date TEXT NOT NULL,
    store_id TEXT NOT NULL,
    sku_id TEXT NOT NULL,
    status TEXT NOT NULL,
    assignee_user_id TEXT,
    assignee_name TEXT,
    opened_at TEXT NOT NULL,
    first_check_at TEXT,
    closed_at TEXT,
    sla_due_at TEXT,
    source TEXT NOT NULL DEFAULT 'queue',
    alert_rank INTEGER,
    risk_score REAL,
    product_name TEXT,
    updated_at TEXT NOT NULL,
    UNIQUE (alert_date, store_id, sku_id)
);
CREATE INDEX IF NOT EXISTS ix_cases_store_date ON cases(store_id, alert_date);
CREATE INDEX IF NOT EXISTS ix_cases_status ON cases(status);
CREATE INDEX IF NOT EXISTS ix_cases_assignee ON cases(assignee_user_id);

CREATE TABLE IF NOT EXISTS case_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id INTEGER NOT NULL REFERENCES cases(id),
    created_at TEXT NOT NULL,
    actor_user_id TEXT,
    actor_role TEXT,
    action TEXT NOT NULL,
    from_status TEXT,
    to_status TEXT,
    note TEXT
);
CREATE INDEX IF NOT EXISTS ix_case_events_case ON case_events(case_id);
"""


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _iso(dt: datetime) -> str:
    return dt.astimezone(UTC).replace(microsecond=0).isoformat()


class CaseStore:
    def __init__(self, db_path: str | Path, *, sla_hours: float = 24.0):
        self.db_path = Path(db_path)
        self.sla_hours = float(sla_hours)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._conn()) as con:
            con.executescript(CASE_SCHEMA)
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

    def sync_from_alerts(
        self,
        alerts: pd.DataFrame,
        *,
        day: pd.Timestamp | str,
        store_ids: list[str] | None = None,
    ) -> int:
        """Upsert open cases for today's queue rows. Idempotent on alert key."""
        if alerts is None or alerts.empty:
            return 0
        day_s = str(pd.Timestamp(day).date())
        frame = alerts[alerts["date"].astype(str).str[:10] == day_s].copy()
        if store_ids is not None:
            allowed = {str(s) for s in store_ids}
            frame = frame[frame["store_id"].astype(str).isin(allowed)]
        if frame.empty:
            return 0
        now = _iso(_utc_now())
        due = _iso(_utc_now() + timedelta(hours=self.sla_hours))
        n = 0
        with closing(self._conn()) as con:
            for r in frame.itertuples(index=False):
                sid, sku = str(r.store_id), str(r.sku_id)
                rank = int(getattr(r, "rank", 0) or 0)
                risk = float(getattr(r, "risk_score", 0) or 0)
                pname = str(getattr(r, "product_name", "") or "")
                cur = con.execute(
                    "SELECT id FROM cases WHERE alert_date=? AND store_id=? AND sku_id=?",
                    (day_s, sid, sku),
                ).fetchone()
                if cur is None:
                    con.execute(
                        "INSERT INTO cases "
                        "(alert_date, store_id, sku_id, status, opened_at, sla_due_at, source, "
                        "alert_rank, risk_score, product_name, updated_at) "
                        "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                        (day_s, sid, sku, STATUS_OPEN, now, due, "queue", rank, risk, pname, now),
                    )
                    case_id = con.execute("SELECT last_insert_rowid()").fetchone()[0]
                    con.execute(
                        "INSERT INTO case_events (case_id, created_at, action, to_status, note) VALUES (?,?,?,?,?)",
                        (case_id, now, "case.opened", STATUS_OPEN, "Synced from daily queue"),
                    )
                    n += 1
                else:
                    con.execute(
                        "UPDATE cases SET alert_rank=?, risk_score=?, product_name=?, updated_at=? WHERE id=?",
                        (rank, risk, pname, now, cur["id"]),
                    )
            con.commit()
        return n

    def get(self, alert_date: str, store_id: str, sku_id: str) -> dict[str, Any] | None:
        with closing(self._conn()) as con:
            row = con.execute(
                "SELECT * FROM cases WHERE alert_date=? AND store_id=? AND sku_id=?",
                (str(alert_date)[:10], str(store_id), str(sku_id)),
            ).fetchone()
            return dict(row) if row else None

    def list_for_day(
        self,
        day: pd.Timestamp | str,
        *,
        store_ids: list[str] | None = None,
        status: str | None = None,
    ) -> pd.DataFrame:
        day_s = str(pd.Timestamp(day).date())
        q = "SELECT * FROM cases WHERE alert_date = ?"
        params: list[Any] = [day_s]
        if store_ids is not None:
            if not store_ids:
                return pd.DataFrame()
            placeholders = ",".join("?" * len(store_ids))
            q += f" AND store_id IN ({placeholders})"
            params.extend(str(s) for s in store_ids)
        if status:
            q += " AND status = ?"
            params.append(status)
        q += " ORDER BY CASE WHEN alert_rank IS NULL THEN 1 ELSE 0 END, alert_rank ASC, risk_score DESC"
        with closing(self._conn()) as con:
            return pd.read_sql_query(q, con, params=params)

    def assign(
        self,
        case_id: int,
        *,
        assignee_user_id: str,
        assignee_name: str,
        actor_user_id: str,
        actor_role: str,
    ) -> None:
        now = _iso(_utc_now())
        with closing(self._conn()) as con:
            row = con.execute("SELECT status FROM cases WHERE id=?", (case_id,)).fetchone()
            if row is None:
                raise ValueError("Case not found")
            from_st = row["status"]
            to_st = STATUS_ASSIGNED if from_st == STATUS_OPEN else from_st
            con.execute(
                "UPDATE cases SET status=?, assignee_user_id=?, assignee_name=?, updated_at=? WHERE id=?",
                (to_st, assignee_user_id, assignee_name, now, case_id),
            )
            con.execute(
                "INSERT INTO case_events "
                "(case_id, created_at, actor_user_id, actor_role, action, from_status, to_status, note) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (
                    case_id,
                    now,
                    actor_user_id,
                    actor_role,
                    "case.assign",
                    from_st,
                    to_st,
                    f"Assigned to {assignee_name}",
                ),
            )
            con.commit()

    def transition(
        self,
        case_id: int,
        to_status: str,
        *,
        actor_user_id: str,
        actor_role: str,
        note: str = "",
        mark_first_check: bool = False,
    ) -> None:
        if to_status not in STATUSES:
            raise ValueError(f"Unknown status '{to_status}'")
        now = _iso(_utc_now())
        with closing(self._conn()) as con:
            row = con.execute("SELECT status, first_check_at FROM cases WHERE id=?", (case_id,)).fetchone()
            if row is None:
                raise ValueError("Case not found")
            from_st = row["status"]
            first = row["first_check_at"]
            closed = now if to_status in (STATUS_CLOSED, STATUS_FOLLOW_UP) else None
            if mark_first_check and not first:
                first = now
            con.execute(
                "UPDATE cases SET status=?, first_check_at=?, closed_at=COALESCE(?, closed_at), "
                "updated_at=? WHERE id=?",
                (to_status, first, closed, now, case_id),
            )
            con.execute(
                "INSERT INTO case_events "
                "(case_id, created_at, actor_user_id, actor_role, action, from_status, to_status, note) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (case_id, now, actor_user_id, actor_role, "case.transition", from_st, to_status, (note or "")[:300]),
            )
            con.commit()

    def overdue_count(self, day: pd.Timestamp | str, *, store_ids: list[str] | None = None) -> int:
        day_s = str(pd.Timestamp(day).date())
        now = _iso(_utc_now())
        openish = (
            STATUS_OPEN,
            STATUS_ASSIGNED,
            STATUS_IN_PROGRESS,
            STATUS_AWAITING_DUAL_COUNT,
            STATUS_ESCALATED,
        )
        ph = ",".join("?" * len(openish))
        q = (
            f"SELECT COUNT(*) FROM cases WHERE alert_date=? AND status IN ({ph}) "
            "AND sla_due_at IS NOT NULL AND sla_due_at < ?"
        )
        params: list[Any] = [day_s, *openish, now]
        if store_ids is not None:
            if not store_ids:
                return 0
            placeholders = ",".join("?" * len(store_ids))
            q += f" AND store_id IN ({placeholders})"
            params.extend(str(s) for s in store_ids)
        with closing(self._conn()) as con:
            return int(con.execute(q, params).fetchone()[0])

    def sla_summary(self, day: pd.Timestamp | str, *, store_ids: list[str] | None = None) -> dict[str, Any]:
        """Median hours alert→first_check + overdue open cases (WP0.4)."""
        df = self.list_for_day(day, store_ids=store_ids)
        overdue = self.overdue_count(day, store_ids=store_ids)
        if df.empty:
            return {
                "available": False,
                "n_cases": 0,
                "n_overdue": 0,
                "median_hours_to_check": None,
                "sla_hours": self.sla_hours,
            }
        checked = df[df["first_check_at"].notna() & df["opened_at"].notna()].copy()
        median = None
        if len(checked):
            opened = pd.to_datetime(checked["opened_at"], utc=True, errors="coerce")
            first = pd.to_datetime(checked["first_check_at"], utc=True, errors="coerce")
            hours = (first - opened).dt.total_seconds() / 3600.0
            hours = hours.dropna()
            if len(hours):
                median = float(hours.median())
        return {
            "available": True,
            "n_cases": int(len(df)),
            "n_overdue": int(overdue),
            "median_hours_to_check": median,
            "sla_hours": self.sla_hours,
            "n_open": int(
                df["status"]
                .isin([STATUS_OPEN, STATUS_ASSIGNED, STATUS_IN_PROGRESS, STATUS_AWAITING_DUAL_COUNT, STATUS_ESCALATED])
                .sum()
            ),
        }
