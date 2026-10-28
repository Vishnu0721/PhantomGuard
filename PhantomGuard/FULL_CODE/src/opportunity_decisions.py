"""Phase D — manager decisions on Sales Opportunities (soft approval only).

Accepted / Deferred / Rejected are local ops notes. They never replenish stock,
change prices, retrain models, or alter ranking / submission.
Stored in the same SQLite file as audits (separate table).
"""
from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path

import pandas as pd

DECISIONS = ("Accepted", "Deferred", "Rejected")

SCHEMA = """
CREATE TABLE IF NOT EXISTS opportunity_decisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    as_of_date TEXT NOT NULL,
    store_id TEXT NOT NULL,
    sku_id TEXT NOT NULL,
    decision TEXT NOT NULL,
    diagnosis_code TEXT,
    diagnosis_label TEXT,
    lookback_days INTEGER,
    manager TEXT,
    notes TEXT
);
CREATE INDEX IF NOT EXISTS ix_opp_dec_key ON opportunity_decisions(as_of_date, store_id, sku_id);
CREATE INDEX IF NOT EXISTS ix_opp_dec_sku ON opportunity_decisions(store_id, sku_id);
"""


class OpportunityDecisionStore:
    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._conn()) as con:
            con.executescript(SCHEMA)
            con.commit()

    def _conn(self):
        con = sqlite3.connect(self.db_path, timeout=30)
        try:
            con.execute("PRAGMA journal_mode=WAL")
        except sqlite3.Error:
            pass
        return con

    def record(
        self,
        *,
        as_of_date: str,
        store_id: str,
        sku_id: str,
        decision: str,
        diagnosis_code: str | None = None,
        diagnosis_label: str | None = None,
        lookback_days: int | None = None,
        manager: str | None = None,
        notes: str | None = None,
    ) -> int:
        if decision not in DECISIONS:
            raise ValueError(f"Unknown decision '{decision}'. Allowed: {DECISIONS}")
        with closing(self._conn()) as con:
            cur = con.execute(
                "INSERT INTO opportunity_decisions "
                "(created_at, as_of_date, store_id, sku_id, decision, diagnosis_code, "
                "diagnosis_label, lookback_days, manager, notes) "
                "VALUES (?,?,?,?,?,?,?,?,?,?)",
                (
                    datetime.now().isoformat(timespec="seconds"),
                    str(as_of_date)[:10],
                    str(store_id),
                    str(sku_id),
                    decision,
                    diagnosis_code,
                    diagnosis_label,
                    lookback_days,
                    (manager or "").strip()[:80] or None,
                    (notes or "").strip()[:1000] or None,
                ),
            )
            con.commit()
            return int(cur.lastrowid)

    def all(self) -> pd.DataFrame:
        with closing(self._conn()) as con:
            return pd.read_sql_query(
                "SELECT * FROM opportunity_decisions ORDER BY id DESC", con
            )

    def latest_for_as_of(self, as_of_date) -> pd.DataFrame:
        """Latest decision per store×SKU for one business as-of date."""
        df = self.all()
        if df.empty:
            return df
        day = pd.Timestamp(as_of_date).strftime("%Y-%m-%d")
        df = df[df["as_of_date"].astype(str).str[:10] == day]
        if df.empty:
            return df
        return df.sort_values("id").groupby(["store_id", "sku_id"], as_index=False).tail(1)

    def latest_any(self, store_id: str, sku_id: str) -> dict | None:
        """Most recent decision for a store×SKU across as-of dates."""
        df = self.all()
        if df.empty:
            return None
        hit = df[
            (df["store_id"].astype(str) == str(store_id))
            & (df["sku_id"].astype(str) == str(sku_id))
        ]
        if hit.empty:
            return None
        return hit.sort_values("id").iloc[-1].to_dict()

    def summary(self, as_of_date=None) -> dict:
        df = self.latest_for_as_of(as_of_date) if as_of_date is not None else self.all()
        if as_of_date is None and len(df):
            df = df.sort_values("id").groupby(["store_id", "sku_id"], as_index=False).tail(1)
        by = df["decision"].value_counts().to_dict() if len(df) else {}
        return {
            "n": int(len(df)),
            "accepted": int(by.get("Accepted", 0)),
            "deferred": int(by.get("Deferred", 0)),
            "rejected": int(by.get("Rejected", 0)),
            "by_decision": by,
        }
