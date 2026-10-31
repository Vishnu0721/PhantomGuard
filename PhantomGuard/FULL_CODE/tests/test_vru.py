"""VRU V0–V4 — clearance certificates (ops-only; no ranking / P@20)."""

from __future__ import annotations

import json

import pytest

from src.adjustment_proposals import AdjustmentProposalStore
from src.integrations.erp_stub import would_post_replenishment_unlock
from src.vru import (
    CAUSE_CODES,
    STATUS_CONSUMED,
    STATUS_ISSUED,
    STATUS_REVOKED,
    ClearanceCertificateStore,
    evaluate_clearance_eligibility,
    vru_enabled,
)

VRU_CFG = {
    "innovations": {
        "vru": {
            "enabled": True,
            "affects_ranking": False,
            "affects_submission": False,
            "require_confirmed_outcome": True,
            "require_physical_count": True,
            "require_cause_code": True,
            "require_backroom_checked": True,
            "certificate_ttl_hours": 48,
            "policy_version": "vru-1",
        }
    },
    "ops": {"dual_count_gap_rupees": 5000},
}


def test_vru_enabled_rejects_ranking_flags():
    assert vru_enabled(VRU_CFG) is True
    bad = {
        "innovations": {
            "vru": {"enabled": True, "affects_ranking": True, "affects_submission": False}
        }
    }
    assert vru_enabled(bad) is False
    assert vru_enabled({"innovations": {"vru": {"enabled": False}}}) is False


def test_eligibility_missing_fields():
    miss = evaluate_clearance_eligibility(
        outcome="Item found on shelf (false alert)",
        units_found=None,
        corrected_on_hand=None,
        gap_rupees=100,
        dual_cleared=True,
        cause_code=None,
        backroom_checked=False,
        cfg=VRU_CFG,
    )
    assert miss["ok"] is False
    assert "confirmed_outcome" in miss["missing"]
    assert "physical_count" in miss["missing"]
    assert "cause_code" in miss["missing"]
    assert "backroom_checked" in miss["missing"]


def test_eligibility_dual_pending_blocks():
    miss = evaluate_clearance_eligibility(
        outcome="Confirmed phantom - shelf empty",
        units_found=0,
        corrected_on_hand=0,
        gap_rupees=9000,
        dual_cleared=False,
        cause_code=CAUSE_CODES[0],
        backroom_checked=True,
        cfg=VRU_CFG,
    )
    assert miss["ok"] is False
    assert "dual_count_pending" in miss["missing"]


def test_issue_consume_revoke(tmp_path):
    store = ClearanceCertificateStore(tmp_path / "a.db")
    cert = store.issue(
        audit_id=1,
        dual_gate_id=None,
        alert_date="2026-06-01",
        store_id="S1",
        sku_id="SKU1",
        system_on_hand=8,
        units_found=0,
        corrected_on_hand=0,
        gap_rupees=400,
        cause_code=CAUSE_CODES[0],
        backroom_checked=True,
        outcome="Confirmed phantom - shelf empty",
        inspector_user_id="u1",
        inspector_name="Alex",
        cfg=VRU_CFG,
    )
    assert cert["status"] == STATUS_ISSUED
    assert cert["replenishment_eligible"] == 1
    assert cert["evidence_hash"]
    packet = json.loads(cert["unlock_packet_json"])
    assert packet["certificate_id"] == cert["certificate_id"]
    assert packet["live"] is False

    store.attach_proposal(cert["certificate_id"], 99)
    assert store.get_by_certificate_id(cert["certificate_id"])["adjustment_proposal_id"] == 99

    consumed = store.consume(cert["certificate_id"])
    assert consumed["status"] == STATUS_CONSUMED
    with pytest.raises(ValueError):
        store.consume(cert["certificate_id"])

    cert2 = store.issue(
        audit_id=2,
        dual_gate_id=None,
        alert_date="2026-06-01",
        store_id="S1",
        sku_id="SKU2",
        system_on_hand=3,
        units_found=0,
        corrected_on_hand=None,
        gap_rupees=100,
        cause_code="DAMAGE_OR_EXPIRED",
        backroom_checked=True,
        outcome="Damaged or expired stock found",
        inspector_user_id="u1",
        inspector_name="Alex",
        cfg=VRU_CFG,
    )
    revoked = store.revoke(cert2["certificate_id"], note="admin")
    assert revoked["status"] == STATUS_REVOKED
    summary = store.summary()
    assert summary["n_certificates"] >= 2
    assert summary["by_status"][STATUS_CONSUMED] >= 1
    assert summary["by_status"][STATUS_REVOKED] >= 1


def test_approve_blocked_when_certificate_revoked(tmp_path):
    vru = ClearanceCertificateStore(tmp_path / "a.db")
    cert = vru.issue(
        audit_id=9,
        dual_gate_id=None,
        alert_date="2026-06-01",
        store_id="S1",
        sku_id="A",
        system_on_hand=10,
        units_found=0,
        corrected_on_hand=0,
        gap_rupees=200,
        cause_code=CAUSE_CODES[0],
        backroom_checked=True,
        outcome="Confirmed phantom - shelf empty",
        inspector_user_id="u1",
        inspector_name="Alex",
        cfg=VRU_CFG,
    )
    adj = AdjustmentProposalStore(tmp_path / "a.db", erp_sink=tmp_path / "erp.jsonl")
    pid = adj.create(
        case_id=1,
        audit_id=9,
        alert_date="2026-06-01",
        store_id="S1",
        sku_id="A",
        system_on_hand=10,
        proposed_on_hand=0,
        reason="empty",
        requested_by_user_id="u1",
        requested_by_name="Alex",
        certificate_id=cert["certificate_id"],
    )
    vru.revoke(cert["certificate_id"], note="admin")
    with pytest.raises(ValueError, match="not issuable"):
        adj.decide(pid, approve=True, actor_user_id="u2", actor_role="lp_manager")
    assert adj.get(pid)["status"] == "pending"
    assert not (tmp_path / "erp.jsonl").exists()


def test_approve_adjustment_consumes_certificate_and_unlock_stub(tmp_path):
    vru = ClearanceCertificateStore(tmp_path / "a.db")
    cert = vru.issue(
        audit_id=9,
        dual_gate_id=None,
        alert_date="2026-06-01",
        store_id="S1",
        sku_id="A",
        system_on_hand=10,
        units_found=0,
        corrected_on_hand=0,
        gap_rupees=200,
        cause_code=CAUSE_CODES[0],
        backroom_checked=True,
        outcome="Confirmed phantom - shelf empty",
        inspector_user_id="u1",
        inspector_name="Alex",
        cfg=VRU_CFG,
    )
    adj = AdjustmentProposalStore(tmp_path / "a.db", erp_sink=tmp_path / "erp.jsonl")
    pid = adj.create(
        case_id=1,
        audit_id=9,
        alert_date="2026-06-01",
        store_id="S1",
        sku_id="A",
        system_on_hand=10,
        proposed_on_hand=0,
        reason="empty",
        requested_by_user_id="u1",
        requested_by_name="Alex",
        certificate_id=cert["certificate_id"],
    )
    vru.attach_proposal(cert["certificate_id"], pid)
    out = adj.decide(pid, approve=True, actor_user_id="u2", actor_role="lp_manager", note="ok")
    assert out["proposal"]["status"] == "approved"
    assert out["erp_stub"]["certificate_id"] == cert["certificate_id"]
    assert out["unlock_stub"]["live"] is False
    assert out["unlock_stub"]["certificate_id"] == cert["certificate_id"]
    assert vru.get_by_certificate_id(cert["certificate_id"])["status"] == STATUS_CONSUMED
    lines = (tmp_path / "erp.jsonl").read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) >= 2
    actions = {json.loads(x)["action"] for x in lines}
    assert "POST /inventory/adjustments" in actions
    assert "POST /inventory/replenishment-unlock" in actions


def test_unlock_stub_requires_certificate():
    with pytest.raises(ValueError):
        would_post_replenishment_unlock(
            certificate_id="",
            store_id="S1",
            sku_id="A",
            proposed_on_hand=0,
            cause_code=None,
            evidence_hash=None,
            valid_until=None,
            policy_version=None,
            approved_by="u2",
        )


def test_innovation_metrics_vru_funnel():
    import pandas as pd

    from src.innovation_metrics import measure_innovation_day

    alerts = pd.DataFrame(
        {
            "date": [pd.Timestamp("2026-06-01")] * 2,
            "store_id": ["S1", "S1"],
            "sku_id": ["A", "B"],
            "rank": [1, 2],
            "risk_score": [80.0, 70.0],
            "unit_price": [10.0, 10.0],
            "on_hand": [5, 5],
        }
    )
    supply = pd.DataFrame()
    audits = pd.DataFrame(
        [
            {
                "alert_date": "2026-06-01",
                "store_id": "S1",
                "sku_id": "A",
                "outcome": "Confirmed phantom - shelf empty",
            }
        ]
    )
    report = measure_innovation_day(
        day="2026-06-01",
        alerts=alerts,
        supply=supply,
        audits=audits,
        cfg=VRU_CFG,
        official_p20=0.792054,
        vru_summary={
            "n_certificates": 1,
            "by_status": {"issued": 1, "consumed": 0, "revoked": 0, "expired": 0},
            "n_replenishment_eligible_issued": 1,
        },
    )
    assert report["vru"]["available"] is True
    assert report["vru"]["n_certificates"] == 1
    assert report["vru"]["n_confirmed_audits_day"] == 1
    assert report["guardrails"]["vru_affects_ranking"] is False
    assert report["official_p20_locked"] == 0.792054
