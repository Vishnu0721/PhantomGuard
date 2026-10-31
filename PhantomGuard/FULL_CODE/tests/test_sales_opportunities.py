"""Phase-3 Sales Opportunities — diagnosis rules only (no panel I/O required)."""

from __future__ import annotations

import pandas as pd

from src.sales_opportunities import (
    DIAGNOSES,
    SHELF_OK_OUTCOMES,
    diagnose_opportunity,
    enrich_opportunities,
    gap_score,
)


def test_shelf_availability_when_stock_and_sales_gap():
    d = diagnose_opportunity(
        {
            "actual_units": 2,
            "expected_units": 20,
            "on_hand_asof": 8,
            "n_days": 7,
            "n_missing": 0,
        }
    )
    assert d["diagnosis_code"] == "shelf_availability"
    assert d["status"] == DIAGNOSES["shelf_availability"]["status"]
    note = d["hypothesis_note"].lower()
    assert "hypothesis" in note or "not prove" in note or "proof" in note


def test_data_issue_when_half_window_missing():
    d = diagnose_opportunity(
        {
            "actual_units": 0,
            "expected_units": 0,
            "on_hand_asof": 5,
            "n_days": 7,
            "n_missing": 5,
        }
    )
    assert d["diagnosis_code"] == "data_issue"
    assert "reporting" in d["recommended_action"].lower()


def test_weak_demand_when_expected_tiny():
    d = diagnose_opportunity(
        {
            "actual_units": 0.2,
            "expected_units": 0.5,
            "on_hand_asof": 3,
            "n_days": 7,
            "n_missing": 0,
        }
    )
    assert d["diagnosis_code"] == "weak_demand"


def test_demand_or_merch_after_shelf_ok_outcome():
    outcome = next(iter(SHELF_OK_OUTCOMES))
    d = diagnose_opportunity(
        {"actual_units": 1, "expected_units": 12, "on_hand_asof": 4, "n_days": 7, "n_missing": 0},
        latest_outcome=outcome,
    )
    assert d["diagnosis_code"] == "demand_or_merch"
    assert "hypothesis" in d["hypothesis_note"].lower()


def test_preventable_loss_needs_repeated_audits():
    d = diagnose_opportunity(
        {"actual_units": 0, "expected_units": 10, "on_hand_asof": 2, "n_days": 7, "n_missing": 0},
        n_loss_audits=2,
    )
    assert d["diagnosis_code"] == "preventable_loss"
    # One loss audit is not enough — falls through to shelf rule
    d1 = diagnose_opportunity(
        {"actual_units": 0, "expected_units": 10, "on_hand_asof": 2, "n_days": 7, "n_missing": 0},
        n_loss_audits=1,
    )
    assert d1["diagnosis_code"] == "shelf_availability"


def test_enrich_attaches_columns_and_gap():
    frame = pd.DataFrame(
        [
            {
                "store_id": "S1",
                "sku_id": "K1",
                "product_name": "X",
                "actual_units": 1,
                "expected_units": 10,
                "on_hand_asof": 5,
                "n_days": 7,
                "n_missing": 0,
            }
        ]
    )
    out = enrich_opportunities(frame)
    assert "diagnosis_code" in out.columns
    assert "recommended_action" in out.columns
    assert gap_score(out.iloc[0]) == 9.0


def test_enrich_uses_audit_loss_counts():
    frame = pd.DataFrame(
        [
            {
                "store_id": "S1",
                "sku_id": "K1",
                "actual_units": 0,
                "expected_units": 8,
                "on_hand_asof": 3,
                "n_days": 7,
                "n_missing": 0,
            }
        ]
    )
    audits = pd.DataFrame(
        [
            {"id": 1, "store_id": "S1", "sku_id": "K1", "outcome": "Confirmed phantom - shelf empty"},
            {"id": 2, "store_id": "S1", "sku_id": "K1", "outcome": "Damaged or expired stock found"},
        ]
    )
    out = enrich_opportunities(frame, audits)
    assert out.iloc[0]["diagnosis_code"] == "preventable_loss"
