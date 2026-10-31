"""Plan 1 S1 — shrink review from audits only (no fabricated physical series)."""

from __future__ import annotations

import pandas as pd

from src.shrink_review import (
    STATUS_INVESTIGATE,
    STATUS_OK,
    STATUS_RESOLVED,
    STATUS_UNDER_REVIEW,
    build_shrink_review,
    latest_count_snapshot,
    physical_count_from_audit,
    shrink_status,
    shrink_summary,
    stock_variance,
)


def test_physical_prefers_corrected_over_shelf():
    assert physical_count_from_audit({"units_found": 2, "corrected_on_hand": 5}) == 5
    assert physical_count_from_audit({"units_found": 2, "corrected_on_hand": None}) == 2
    assert physical_count_from_audit({"units_found": None, "corrected_on_hand": None}) is None


def test_variance_positive_means_system_higher():
    assert stock_variance(20, 14) == 6
    assert stock_variance(10, 10) == 0
    assert stock_variance(5, 8) == -3
    assert stock_variance(10, None) is None
    assert stock_variance(None, 4) is None


def test_shrink_status_rules():
    assert shrink_status(outcome="Confirmed phantom - shelf empty", variance=6) == STATUS_INVESTIGATE
    assert (
        shrink_status(
            outcome="Confirmed phantom - shelf empty",
            follow_up_needed=True,
            variance=6,
        )
        == STATUS_UNDER_REVIEW
    )
    assert (
        shrink_status(
            outcome="Confirmed phantom - shelf empty",
            follow_up_needed=False,
            action_taken="Corrected system stock",
            variance=6,
        )
        == STATUS_RESOLVED
    )
    assert shrink_status(outcome="Item found on shelf (false alert)", variance=0) == STATUS_OK
    assert shrink_status(outcome="Confirmed phantom - shelf empty", variance=None) is None


def test_build_omits_rows_without_count():
    audits = pd.DataFrame(
        [
            {
                "id": 1,
                "alert_date": "2026-09-01",
                "store_id": "S1",
                "sku_id": "A",
                "outcome": "Confirmed phantom - shelf empty",
                "units_found": None,
                "corrected_on_hand": None,
                "follow_up_needed": 0,
                "action_taken": None,
            },
            {
                "id": 2,
                "alert_date": "2026-09-01",
                "store_id": "S1",
                "sku_id": "B",
                "outcome": "Confirmed phantom - shelf empty",
                "units_found": 0,
                "corrected_on_hand": None,
                "follow_up_needed": 0,
                "action_taken": None,
            },
        ]
    )
    alerts = pd.DataFrame(
        [
            {
                "date": "2026-09-01",
                "store_id": "S1",
                "sku_id": "A",
                "on_hand": 10,
                "product_name": "A",
                "unit_price": 50,
            },
            {
                "date": "2026-09-01",
                "store_id": "S1",
                "sku_id": "B",
                "on_hand": 10,
                "product_name": "B",
                "unit_price": 50,
                "possible_cause_label": "Theft or damage",
            },
        ]
    )
    rev = build_shrink_review(audits, alerts)
    assert len(rev) == 1
    assert rev.iloc[0]["sku_id"] == "B"
    assert rev.iloc[0]["variance"] == 10
    assert not bool(rev.iloc[0]["theft_claim"])
    assert "Theft" in str(rev.iloc[0]["cause_hint"])
    summ = shrink_summary(rev)
    assert summ["n_discrepancies"] == 1
    assert summ["n_confirmed_shortages"] == 1


def test_latest_snapshot_uncounted():
    snap = latest_count_snapshot(None, store_id="S1", sku_id="A", system_on_hand=12)
    assert snap["available"] is False
    assert snap["system_on_hand"] == 12
    assert "not counted" in snap["note"].lower()


def test_empty_audits_summary():
    s = shrink_summary(build_shrink_review(pd.DataFrame(), None))
    assert s["available"] is False
    assert s["n_discrepancies"] == 0
