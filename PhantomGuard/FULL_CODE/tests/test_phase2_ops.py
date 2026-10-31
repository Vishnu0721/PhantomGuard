"""Phase 2 — dual-count, adjustment proposals, recurrence escalation."""

from __future__ import annotations

import pandas as pd
import pytest

from src.adjustment_proposals import (
    AdjustmentProposalStore,
    AdjustmentSelfApprovalError,
    should_propose_adjustment,
)
from src.audit_service import OUTCOMES, AuditStore
from src.dual_count import (
    DualCountSelfApprovalError,
    DualCountStore,
    requires_dual_count,
)
from src.escalation import EscalationStore, should_escalate
from src.integrations.erp_stub import would_post_adjustment


def test_requires_dual_count_threshold():
    assert requires_dual_count(5000, threshold=5000) is True
    assert requires_dual_count(4999.9, threshold=5000) is False
    assert requires_dual_count(None, threshold=5000) is False


def test_dual_count_self_approval_blocked(tmp_path):
    store = DualCountStore(tmp_path / "a.db")
    gid = store.open_gate(
        case_id=1,
        alert_date="2026-06-01",
        store_id="S1",
        sku_id="A",
        first_audit_id=10,
        first_user_id="u1",
        first_user_name="Alex",
        gap_rupees=9000,
        threshold_rupees=5000,
    )
    with pytest.raises(DualCountSelfApprovalError):
        store.record_second_count(gid, second_audit_id=11, second_user_id="u1", second_user_name="Alex")
    with pytest.raises(DualCountSelfApprovalError):
        store.approve(gid, approver_user_id="u1", approver_role="lp_manager")
    store.record_second_count(gid, second_audit_id=11, second_user_id="u2", second_user_name="Sam")
    assert store.is_cleared("2026-06-01", "S1", "A") is True
    assert store.may_open_gate("2026-06-01", "S1", "A") is False


def test_dual_count_open_then_pending_blocks_downstream(tmp_path):
    store = DualCountStore(tmp_path / "a.db")
    assert store.is_cleared("2026-06-01", "S1", "A") is True
    assert store.may_open_gate("2026-06-01", "S1", "A") is True
    store.open_gate(
        case_id=1,
        alert_date="2026-06-01",
        store_id="S1",
        sku_id="A",
        first_audit_id=1,
        first_user_id="u1",
        first_user_name="A",
        gap_rupees=8000,
        threshold_rupees=5000,
    )
    assert store.is_cleared("2026-06-01", "S1", "A") is False
    assert store.may_open_gate("2026-06-01", "S1", "A") is False
    assert store.pending_for("2026-06-01", "S1", "A") is not None


def test_dual_count_rejected_does_not_forever_block(tmp_path):
    import sqlite3
    from contextlib import closing

    store = DualCountStore(tmp_path / "a.db")
    gid = store.open_gate(
        case_id=1,
        alert_date="2026-06-01",
        store_id="S1",
        sku_id="A",
        first_audit_id=1,
        first_user_id="u1",
        first_user_name="A",
        gap_rupees=8000,
        threshold_rupees=5000,
    )
    # Mark rejected directly (no public reject API) — still must not forever-block WP2.2.
    with closing(sqlite3.connect(store.db_path)) as con:
        con.execute("UPDATE dual_count_gates SET status='rejected' WHERE id=?", (gid,))
        con.commit()
    assert store.is_cleared("2026-06-01", "S1", "A") is True
    assert store.may_open_gate("2026-06-01", "S1", "A") is True


def test_adjustment_proposal_self_approve_blocked_and_erp_stub(tmp_path):
    assert should_propose_adjustment(outcome=OUTCOMES[0], has_count=True) is True
    assert should_propose_adjustment(outcome=OUTCOMES[1], has_count=True) is False
    store = AdjustmentProposalStore(tmp_path / "a.db", erp_sink=tmp_path / "erp.jsonl")
    pid = store.create(
        case_id=1,
        audit_id=9,
        alert_date="2026-06-01",
        store_id="S1",
        sku_id="A",
        system_on_hand=10,
        proposed_on_hand=0,
        reason="empty shelf",
        requested_by_user_id="u1",
        requested_by_name="Alex",
    )
    with pytest.raises(AdjustmentSelfApprovalError):
        store.decide(pid, approve=True, actor_user_id="u1", actor_role="administrator")
    out = store.decide(pid, approve=True, actor_user_id="u2", actor_role="lp_manager", note="ok")
    assert out["proposal"]["status"] == "approved"
    assert out["erp_stub"]["live"] is False
    assert (tmp_path / "erp.jsonl").exists()


def test_erp_stub_payload():
    p = would_post_adjustment(
        proposal_id=3,
        store_id="S1",
        sku_id="A",
        proposed_on_hand=0,
        reason="test",
        approved_by="u2",
    )
    assert p["live"] is False
    assert p["action"].startswith("POST")


def test_escalation_trigger_and_ack(tmp_path):
    audits = pd.DataFrame(
        [
            {"alert_date": "2026-06-01", "store_id": "S1", "sku_id": "A", "outcome": "Confirmed phantom - shelf empty"},
            {"alert_date": "2026-06-10", "store_id": "S1", "sku_id": "A", "outcome": "Confirmed phantom - shelf empty"},
        ]
    )
    hit, n = should_escalate(
        audits,
        store_id="S1",
        sku_id="A",
        as_of="2026-06-12",
        min_confirmed=2,
        window_days=14,
    )
    assert hit is True and n == 2
    store = EscalationStore(tmp_path / "a.db")
    eid = store.open_if_needed(
        case_id=1,
        store_id="S1",
        sku_id="A",
        n_confirmed=n,
        window_days=14,
    )
    assert eid is not None
    assert (
        store.open_if_needed(
            case_id=1,
            store_id="S1",
            sku_id="A",
            n_confirmed=n,
            window_days=14,
        )
        is None
    )  # idempotent
    store.acknowledge(eid, actor_user_id="lp1", actor_role="lp_manager", note="seen")
    assert store.list_open() == []


def test_attributed_audit_still_required(tmp_path):
    db = AuditStore(tmp_path / "a.db")
    with pytest.raises(PermissionError):
        db.record(alert_date="2026-06-01", store_id="S1", sku_id="A", outcome=OUTCOMES[0])
