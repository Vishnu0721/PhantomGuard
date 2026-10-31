"""Phases 3–6: CSPI↔adaptive bridge, ops digest dry-run, metrics, ERP stub."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from src.adaptive_inspection import REC_DEFER, REC_INSPECT_NOW, REC_SUPPRESS_REPEAT, recommend_action
from src.cspi_store import (
    CLOSE_LOCAL_SHRINK,
    CLOSE_PROMO_MASTER,
    STATUS_CLOSED,
    CspiStore,
)
from src.innovation_metrics import measure_innovation_day
from src.integrations.erp_stub import lookup_supply_chain_context
from src.ops_notify import build_morning_digest, format_digest, send_morning_digest


def test_phase3_close_promo_suppresses_non_top5():
    ans = recommend_action(
        {"rank": 15, "risk_score": 40, "recoverable_next_h": 100, "store_id": "S1", "sku_id": "K1"},
        cspi_close_reason=CLOSE_PROMO_MASTER,
        as_of="2026-07-15",
    )
    assert ans["recommendation"] == REC_SUPPRESS_REPEAT


def test_phase3_close_local_shrink_reenable():
    ans = recommend_action(
        {"rank": 15, "risk_score": 40, "recoverable_next_h": 100, "store_id": "S1", "sku_id": "K1"},
        cspi_close_reason=CLOSE_LOCAL_SHRINK,
        as_of="2026-07-15",
    )
    assert ans["recommendation"] == REC_INSPECT_NOW


def test_phase3_top5_still_wins_over_close_reason():
    ans = recommend_action(
        {
            "rank": 2,
            "risk_score": 40,
            "recoverable_next_h": 100,
            "store_id": "S1",
            "sku_id": "K1",
            "confidence_lane": "count_now",
        },
        cspi_close_reason=CLOSE_PROMO_MASTER,
        as_of="2026-07-15",
    )
    assert ans["recommendation"] == REC_INSPECT_NOW


def test_phase3_open_cspi_defers():
    ans = recommend_action(
        {"rank": 12, "risk_score": 50, "recoverable_next_h": 100, "store_id": "S1", "sku_id": "K1"},
        open_cspi=True,
        as_of="2026-07-15",
    )
    assert ans["recommendation"] == REC_DEFER


def test_cspi_store_close_reason(tmp_path: Path):
    store = CspiStore(tmp_path / "c.db")
    store.upsert_open(cspi_id="CSPI-1", alert_date="2026-07-15", sku_id="SKU-A", n_stores=4)
    store.set_status("CSPI-1", STATUS_CLOSED, close_reason=CLOSE_PROMO_MASTER, updated_by="t")
    pol = store.sku_policy_for_date("2026-07-15")
    assert pol["SKU-A"]["close_reason"] == CLOSE_PROMO_MASTER


def test_ops_digest_dry_run(tmp_path: Path):
    day = pd.Timestamp("2026-07-15")
    alerts = pd.DataFrame(
        [
            {
                "date": day,
                "store_id": "S1",
                "sku_id": "K1",
                "product_name": "P",
                "rank": 1,
                "risk_score": 90,
                "recoverable_next_h": 1000,
            },
            {
                "date": day,
                "store_id": "S1",
                "sku_id": "K2",
                "product_name": "Q",
                "rank": 6,
                "risk_score": 40,
                "recoverable_next_h": 100,
            },
        ]
    )
    supply = pd.DataFrame(
        [
            {
                "date": day,
                "sku_id": "K9",
                "product_name": "Chain",
                "category": "X",
                "n_stores": 5,
                "peer_ratio_7": 0.1,
                "score": 80,
            },
        ]
    )
    payload = build_morning_digest(
        day=day,
        alerts=alerts,
        supply=supply,
        case_sla={"n_overdue": 2},
        cfg={},
    )
    assert payload["n_top5"] == 1
    assert payload["n_cspi"] == 1
    subject, text, _html = format_digest(payload)
    assert "Top-5" in subject
    root = tmp_path / "run"
    root.mkdir()
    result = send_morning_digest(
        to_email="ops@example.com",
        payload=payload,
        paths_root=root,
        cfg={"innovations": {"ops_notify": {"enabled": True, "max_emails_per_day": 5}}},
        dry_run=True,
    )
    assert result["ok"] and result.get("dry_run")


def test_innovation_metrics_shape():
    day = pd.Timestamp("2026-07-15")
    alerts = pd.DataFrame(
        [
            {
                "date": day,
                "store_id": "S1",
                "sku_id": "K1",
                "rank": 1,
                "risk_score": 90,
                "recoverable_next_h": 5000,
                "confidence_lane": "count_now",
            },
            {
                "date": day,
                "store_id": "S1",
                "sku_id": "K2",
                "rank": 18,
                "risk_score": 20,
                "recoverable_next_h": 10,
                "confidence_lane": "verify",
            },
        ]
    )
    supply = pd.DataFrame(
        [
            {
                "date": day,
                "sku_id": "K9",
                "product_name": "C",
                "category": "X",
                "n_stores": 4,
                "peer_ratio_7": 0.2,
                "score": 70,
            },
            {
                "date": day,
                "sku_id": "K8",
                "product_name": "D",
                "category": "X",
                "n_stores": 2,
                "peer_ratio_7": 0.2,
                "score": 60,
            },
        ]
    )
    report = measure_innovation_day(
        day=day,
        alerts=alerts,
        supply=supply,
        cfg={
            "innovations": {
                "cspi": {"min_stores": 3, "max_peer_ratio": 0.4, "affects_submission": False},
                "adaptive_inspection": {"affects_ranking": False, "count_now_ranks": 5},
            }
        },
        official_p20=0.792054,
    )
    assert report["cspi"]["n_cases"] == 1
    assert report["official_p20_locked"] == 0.792054
    assert report["guardrails"]["adaptive_affects_ranking"] is False


def test_erp_stub_no_fake_supplier():
    ctx = lookup_supply_chain_context(sku_id="SKU-A", store_ids=["S1", "S2"])
    assert ctx["available"] is False
    assert ctx["supplier_id"] is None
    assert ctx["live"] is False
