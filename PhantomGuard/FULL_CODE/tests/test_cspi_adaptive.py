"""Phase 0–2: CSPI + adaptive inspection (display/ops only — no ranking side effects)."""

from __future__ import annotations

import pandas as pd

from src.adaptive_inspection import (
    REC_DEFER,
    REC_INSPECT_NOW,
    REC_SUPPRESS_REPEAT,
    attach_recommendations,
    recommend_action,
)
from src.cspi import HYP_PEER_SILENCE, build_cspi_candidates, enrich_hypotheses
from src.cspi_store import STATUS_REVIEWED, CspiStore


def test_cspi_candidates_min_stores():
    day = pd.Timestamp("2026-07-15")
    supply = pd.DataFrame(
        [
            {
                "date": day,
                "sku_id": "SKU-A",
                "product_name": "A",
                "category": "X",
                "n_stores": 5,
                "peer_ratio_7": 0.2,
                "score": 80,
            },
            {
                "date": day,
                "sku_id": "SKU-B",
                "product_name": "B",
                "category": "X",
                "n_stores": 2,
                "peer_ratio_7": 0.1,
                "score": 90,
            },
            {
                "date": day,
                "sku_id": "SKU-C",
                "product_name": "C",
                "category": "X",
                "n_stores": 4,
                "peer_ratio_7": 0.9,
                "score": 70,
            },
        ]
    )
    out = build_cspi_candidates(supply, day=day, min_stores=3, max_peer_ratio=0.4)
    assert list(out["sku_id"]) == ["SKU-A"]
    assert out.iloc[0]["cspi_id"].startswith("CSPI-")
    assert HYP_PEER_SILENCE in out.iloc[0]["hypotheses"]


def test_cspi_enrich_promo_and_freeze():
    day = pd.Timestamp("2026-07-15")
    cand = build_cspi_candidates(
        pd.DataFrame(
            [
                {
                    "date": day,
                    "sku_id": "SKU-A",
                    "product_name": "A",
                    "category": "X",
                    "n_stores": 4,
                    "peer_ratio_7": 0.1,
                    "score": 50,
                }
            ]
        ),
        day=day,
        min_stores=3,
    )
    members = pd.DataFrame(
        [
            {"promo_flag": 1, "stock_unchanged_days": 10},
            {"promo_flag": 1, "stock_unchanged_days": 8},
            {"promo_flag": 0, "stock_unchanged_days": 9},
        ]
    )
    out = enrich_hypotheses(cand, {"SKU-A": members})
    hyp = out.iloc[0]["hypotheses"]
    assert "PEER_SILENCE" in hyp
    assert "PROMO_COINCIDENCE" in hyp
    assert "INVENTORY_SYNC_SUSPECT" in hyp


def test_cspi_store_roundtrip(tmp_path):
    store = CspiStore(tmp_path / "cspi.db")
    store.upsert_open(
        cspi_id="CSPI-1",
        alert_date="2026-07-15",
        sku_id="SKU-A",
        product_name="A",
        n_stores=4,
        peer_ratio_7=0.2,
        hypotheses="PEER_SILENCE",
    )
    store.set_status("CSPI-1", STATUS_REVIEWED, updated_by="tester")
    row = store.get("CSPI-1")
    assert row["status"] == STATUS_REVIEWED
    assert store.statuses_for_date("2026-07-15")["CSPI-1"] == STATUS_REVIEWED


def test_adaptive_never_suppresses_top5():
    ans = recommend_action(
        {
            "rank": 2,
            "risk_score": 40,
            "recoverable_next_h": 10,
            "store_id": "S1",
            "sku_id": "K1",
            "confidence_lane": "count_now",
        },
        audits=None,
        as_of="2026-07-15",
    )
    assert ans["recommendation"] == REC_INSPECT_NOW
    assert ans["suppress_allowed"] is False


def test_adaptive_defer_when_open_cspi():
    ans = recommend_action(
        {"rank": 15, "risk_score": 50, "recoverable_next_h": 100, "store_id": "S1", "sku_id": "K1"},
        open_cspi=True,
        as_of="2026-07-15",
    )
    assert ans["recommendation"] == REC_DEFER


def test_adaptive_suppress_after_repeated_clears():
    audits = pd.DataFrame(
        [
            {"store_id": "S1", "sku_id": "K1", "alert_date": "2026-07-10", "outcome": "Found OK on shelf"},
            {"store_id": "S1", "sku_id": "K1", "alert_date": "2026-07-12", "outcome": "Present / no issue"},
            {"store_id": "S1", "sku_id": "K1", "alert_date": "2026-07-14", "outcome": "Found OK on shelf"},
        ]
    )
    ans = recommend_action(
        {"rank": 18, "risk_score": 30, "recoverable_next_h": 50, "store_id": "S1", "sku_id": "K1"},
        audits=audits,
        as_of="2026-07-15",
        suppress_min_checks=3,
    )
    assert ans["recommendation"] == REC_SUPPRESS_REPEAT


def test_attach_recommendations_preserves_rows():
    alerts = pd.DataFrame(
        [
            {
                "date": "2026-07-15",
                "store_id": "S1",
                "sku_id": "K1",
                "rank": 1,
                "risk_score": 90,
                "recoverable_next_h": 5000,
                "confidence_lane": "count_now",
            },
            {
                "date": "2026-07-15",
                "store_id": "S1",
                "sku_id": "K2",
                "rank": 16,
                "risk_score": 40,
                "recoverable_next_h": 100,
                "confidence_lane": "verify",
            },
        ]
    )
    out = attach_recommendations(alerts, as_of="2026-07-15")
    assert len(out) == 2
    assert out.iloc[0]["recommendation"] == REC_INSPECT_NOW
    assert "recommendation_label" in out.columns
