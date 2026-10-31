"""SQLite audit log for physical shelf inspections.

Audit records are stored for review and future CONTROLLED retraining only. Nothing here retrains a
model automatically.
"""

from __future__ import annotations

import math
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path

import pandas as pd

OUTCOMES = [
    "Confirmed phantom - shelf empty",
    "Item found on shelf (false alert)",
    "Item in backroom / misplaced",
    "Damaged or expired stock found",
    "Product delisted / not ranged",
    "Could not inspect",
]
# What the manager did after looking — separate from the shelf outcome.
ACTIONS = [
    "Checked shelf / backroom only",
    "Corrected system stock",
    "Moved stock to shelf",
    "Escalated supply / HQ",
    "No further action (false alert / delisted)",
    "Could not complete check",
    "Other (see notes)",
]
CONFIRMED = {"Confirmed phantom - shelf empty", "Damaged or expired stock found"}
NOT_PHANTOM = {"Item found on shelf (false alert)"}


def _count(value) -> float | None:
    if value is None or value is pd.NA:
        return None
    try:
        if pd.isna(value):
            return None
        number = float(value)
    except (TypeError, ValueError):
        return None
    if math.isnan(number):
        return None
    return number


def confirmed_gap_rupees(on_hand, unit_price, units_found=None, corrected_on_hand=None) -> float | None:
    """Rupee gap for one counted item. None when no count was entered.

    Uses the corrected stock count (all units in the store) when it was entered, otherwise the
    shelf count. Never treats a missing count as zero.
    """
    counted = _count(corrected_on_hand)
    if counted is None:
        counted = _count(units_found)
    stock, price = _count(on_hand), _count(unit_price)
    if counted is None or stock is None or price is None:
        return None
    return max(stock - counted, 0.0) * price


SCHEMA = """
CREATE TABLE IF NOT EXISTS audits (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    alert_date TEXT NOT NULL,
    store_id TEXT NOT NULL,
    sku_id TEXT NOT NULL,
    alert_rank INTEGER,
    risk_score REAL,
    detector TEXT,
    model_version TEXT,
    outcome TEXT NOT NULL,
    units_found INTEGER,
    corrected_on_hand INTEGER,
    inspector TEXT,
    notes TEXT,
    is_synthetic INTEGER NOT NULL DEFAULT 0,
    action_taken TEXT,
    follow_up_needed INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS ix_audits_key ON audits(alert_date, store_id, sku_id);
"""


class AuditStore:
    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._conn()) as con:
            con.executescript(SCHEMA)
            self._migrate(con)
            con.commit()

    def _conn(self):
        # timeout avoids "database is locked" under Streamlit multi-tab / rapid reruns
        con = sqlite3.connect(self.db_path, timeout=30)
        try:
            con.execute("PRAGMA journal_mode=WAL")
        except sqlite3.Error:
            pass
        return con

    @staticmethod
    def _migrate(con: sqlite3.Connection) -> None:
        """Add columns on older DBs without wiping existing audits."""
        cols = {row[1] for row in con.execute("PRAGMA table_info(audits)")}
        if "action_taken" not in cols:
            con.execute("ALTER TABLE audits ADD COLUMN action_taken TEXT")
        if "follow_up_needed" not in cols:
            con.execute("ALTER TABLE audits ADD COLUMN follow_up_needed INTEGER NOT NULL DEFAULT 0")
        if "inspector_user_id" not in cols:
            con.execute("ALTER TABLE audits ADD COLUMN inspector_user_id TEXT")

    def record(
        self,
        *,
        alert_date: str,
        store_id: str,
        sku_id: str,
        outcome: str,
        alert_rank: int | None = None,
        risk_score: float | None = None,
        detector: str | None = None,
        model_version: str | None = None,
        units_found: int | None = None,
        corrected_on_hand: int | None = None,
        inspector: str | None = None,
        notes: str | None = None,
        is_synthetic: bool = False,
        action_taken: str | None = None,
        follow_up_needed: bool = False,
        inspector_user_id: str | None = None,
    ) -> int:
        if outcome not in OUTCOMES:
            raise ValueError(f"Unknown outcome '{outcome}'. Allowed: {OUTCOMES}")
        if action_taken is not None and action_taken not in ACTIONS:
            raise ValueError(f"Unknown action_taken '{action_taken}'. Allowed: {ACTIONS}")
        if units_found is not None and units_found < 0:
            raise ValueError("units_found cannot be negative")
        if corrected_on_hand is not None and corrected_on_hand < 0:
            raise ValueError("corrected_on_hand cannot be negative")
        # WP1.3 — attributed writes only (no anonymous shelf counts).
        uid = str(inspector_user_id).strip() if inspector_user_id else ""
        who = (inspector or "").strip()
        if not uid:
            raise PermissionError("inspector_user_id is required — sign in before recording an inspection.")
        if not who:
            raise PermissionError("inspector display name is required.")
        with closing(self._conn()) as con:
            cur = con.execute(
                "INSERT INTO audits (created_at, alert_date, store_id, sku_id, alert_rank, risk_score, detector, "
                "model_version, outcome, units_found, corrected_on_hand, inspector, notes, is_synthetic, "
                "action_taken, follow_up_needed, inspector_user_id) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    datetime.now().isoformat(timespec="seconds"),
                    str(alert_date)[:10],
                    str(store_id),
                    str(sku_id),
                    alert_rank,
                    risk_score,
                    detector,
                    model_version,
                    outcome,
                    units_found,
                    corrected_on_hand,
                    who[:80],
                    (notes or "").strip()[:1000] or None,
                    int(bool(is_synthetic)),
                    action_taken,
                    int(bool(follow_up_needed)),
                    uid,
                ),
            )
            con.commit()
            return int(cur.lastrowid)

    def all(self) -> pd.DataFrame:
        with closing(self._conn()) as con:
            return pd.read_sql_query("SELECT * FROM audits ORDER BY id DESC", con)

    def latest_per_alert(self) -> pd.DataFrame:
        df = self.all()
        if df.empty:
            return df
        return df.sort_values("id").groupby(["alert_date", "store_id", "sku_id"], as_index=False).tail(1)

    def summary(self) -> dict:
        df = self.latest_per_alert()
        inspected = df[df["outcome"] != "Could not inspect"] if len(df) else df
        n = len(inspected)
        confirmed = int(inspected["outcome"].isin(CONFIRMED).sum()) if n else 0
        follow = (
            int(df["follow_up_needed"].fillna(0).astype(int).sum())
            if len(df) and "follow_up_needed" in df.columns
            else 0
        )
        return {
            "audits": int(len(df)),
            "inspected": int(n),
            "confirmed": confirmed,
            "audit_precision": confirmed / n if n else None,
            "follow_up_needed": follow,
            "by_outcome": df["outcome"].value_counts().to_dict() if len(df) else {},
        }

    def export_training_labels(self, path: str | Path) -> Path:
        """Write audit-derived labels for a FUTURE, reviewed retraining run (never used automatically)."""
        df = self.latest_per_alert()
        df = df[df["outcome"].isin(CONFIRMED | NOT_PHANTOM)].copy()
        df["is_phantom"] = df["outcome"].isin(CONFIRMED).astype(int)
        out = df.rename(columns={"alert_date": "date"})[["date", "store_id", "sku_id", "is_phantom", "outcome"]]
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        out.to_csv(path, index=False)
        return path
