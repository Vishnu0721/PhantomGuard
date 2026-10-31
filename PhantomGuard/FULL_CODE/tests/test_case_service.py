"""Phase 0 case sync + SLA metrics."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pandas as pd

from src.case_service import (
    STATUS_ASSIGNED,
    STATUS_COUNTED,
    STATUS_OPEN,
    CaseStore,
)


def _alerts(day="2026-06-01"):
    return pd.DataFrame(
        [
            {
                "date": pd.Timestamp(day),
                "store_id": "S1",
                "sku_id": "A",
                "rank": 1,
                "risk_score": 0.9,
                "product_name": "Item A",
            },
            {
                "date": pd.Timestamp(day),
                "store_id": "S1",
                "sku_id": "B",
                "rank": 2,
                "risk_score": 0.7,
                "product_name": "Item B",
            },
            {
                "date": pd.Timestamp(day),
                "store_id": "S2",
                "sku_id": "A",
                "rank": 1,
                "risk_score": 0.8,
                "product_name": "Item A",
            },
        ]
    )


def test_sync_from_alerts_idempotent(tmp_path):
    store = CaseStore(tmp_path / "audit.db", sla_hours=24)
    n1 = store.sync_from_alerts(_alerts(), day="2026-06-01")
    n2 = store.sync_from_alerts(_alerts(), day="2026-06-01")
    assert n1 == 3
    assert n2 == 0
    df = store.list_for_day("2026-06-01")
    assert len(df) == 3
    assert set(df["status"]) == {STATUS_OPEN}


def test_store_scoped_sync(tmp_path):
    store = CaseStore(tmp_path / "audit.db", sla_hours=24)
    n = store.sync_from_alerts(_alerts(), day="2026-06-01", store_ids=["S1"])
    assert n == 2
    assert store.list_for_day("2026-06-01", store_ids=["S2"]).empty


def test_assign_and_transition(tmp_path):
    store = CaseStore(tmp_path / "audit.db", sla_hours=24)
    store.sync_from_alerts(_alerts(), day="2026-06-01", store_ids=["S1"])
    crow = store.get("2026-06-01", "S1", "A")
    store.assign(
        int(crow["id"]),
        assignee_user_id="u1",
        assignee_name="Alex",
        actor_user_id="u1",
        actor_role="store_manager",
    )
    crow = store.get("2026-06-01", "S1", "A")
    assert crow["status"] == STATUS_ASSIGNED
    assert crow["assignee_name"] == "Alex"
    store.transition(
        int(crow["id"]),
        STATUS_COUNTED,
        actor_user_id="u1",
        actor_role="store_manager",
        note="Counted",
        mark_first_check=True,
    )
    crow = store.get("2026-06-01", "S1", "A")
    assert crow["status"] == STATUS_COUNTED
    assert crow["first_check_at"]


def test_sla_overdue_and_summary(tmp_path):
    store = CaseStore(tmp_path / "audit.db", sla_hours=1)
    store.sync_from_alerts(_alerts(), day="2026-06-01", store_ids=["S1"])
    # Force SLA due into the past
    import sqlite3
    from contextlib import closing

    past = (datetime.now(UTC) - timedelta(hours=2)).replace(microsecond=0).isoformat()
    with closing(sqlite3.connect(store.db_path)) as con:
        con.execute("UPDATE cases SET sla_due_at = ?", (past,))
        con.commit()
    assert store.overdue_count("2026-06-01", store_ids=["S1"]) == 2
    summ = store.sla_summary("2026-06-01", store_ids=["S1"])
    assert summ["n_overdue"] == 2
    assert summ["n_cases"] == 2
    assert summ["available"] is True
