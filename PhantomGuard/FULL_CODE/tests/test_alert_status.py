"""Phase B — alert status and recent-check rules (no Streamlit)."""

from __future__ import annotations

import pandas as pd

from src.alert_status import (
    RECENT_CHECK_DAYS,
    STATUS_CLOSED,
    STATUS_FILTER_ANY_DONE,
    STATUS_FOLLOW_UP,
    STATUS_INSPECTED,
    STATUS_TO_CHECK,
    attach_queue_status,
    derive_alert_status,
    recent_check,
    status_matches_filter,
)


def test_status_to_check_when_missing_or_could_not():
    assert derive_alert_status(None) == STATUS_TO_CHECK
    assert derive_alert_status("Could not inspect") == STATUS_TO_CHECK


def test_status_follow_up_and_closed():
    assert derive_alert_status("Confirmed phantom - shelf empty", True, "Moved stock to shelf") == STATUS_FOLLOW_UP
    assert (
        derive_alert_status("Item found on shelf (false alert)", False, "No further action (false alert / delisted)")
        == STATUS_CLOSED
    )
    assert derive_alert_status("Confirmed phantom - shelf empty", 1, "Escalated supply / HQ") == STATUS_FOLLOW_UP


def test_status_transition_chain():
    """To check → Inspected → Follow-up / Closed ( mutually exclusive leaves )."""
    assert derive_alert_status(None) == STATUS_TO_CHECK
    assert derive_alert_status("Item in backroom / misplaced", False, None) == STATUS_INSPECTED
    assert derive_alert_status("Item in backroom / misplaced", True, "Moved stock to shelf") == STATUS_FOLLOW_UP
    assert derive_alert_status("Item in backroom / misplaced", False, "Moved stock to shelf") == STATUS_CLOSED
    # Completing follow-up (flag cleared + action) closes
    assert derive_alert_status("Confirmed phantom - shelf empty", False, "Moved stock to shelf") == STATUS_CLOSED


def test_status_inspected_when_action_incomplete():
    assert derive_alert_status("Item in backroom / misplaced", False, None) == STATUS_INSPECTED
    assert derive_alert_status("Item in backroom / misplaced", False, "Could not complete check") == STATUS_INSPECTED


def test_attach_queue_status_for_day():
    queue = pd.DataFrame(
        [
            {"store_id": "S1", "sku_id": "K1", "rank": 1},
            {"store_id": "S1", "sku_id": "K2", "rank": 2},
        ]
    )
    audits = pd.DataFrame(
        [
            {
                "id": 1,
                "alert_date": "2026-09-30",
                "store_id": "S1",
                "sku_id": "K1",
                "outcome": "Confirmed phantom - shelf empty",
                "follow_up_needed": 1,
                "action_taken": "Moved stock to shelf",
                "inspector": "Alex",
                "created_at": "2026-09-30T10:00:00",
            },
        ]
    )
    out = attach_queue_status(queue, audits, "2026-09-30")
    by_sku = out.set_index("sku_id")["status"].to_dict()
    assert by_sku["K1"] == STATUS_FOLLOW_UP
    assert by_sku["K2"] == STATUS_TO_CHECK
    assert out.set_index("sku_id").loc["K1", "done_by"] == "Alex"


def test_status_filter():
    assert status_matches_filter(STATUS_TO_CHECK, [])
    assert status_matches_filter(STATUS_CLOSED, [STATUS_CLOSED])
    assert not status_matches_filter(STATUS_TO_CHECK, [STATUS_CLOSED])
    assert status_matches_filter(STATUS_FOLLOW_UP, [STATUS_FILTER_ANY_DONE])
    assert not status_matches_filter(STATUS_TO_CHECK, [STATUS_FILTER_ANY_DONE])


def test_recent_check_soft_signal():
    audits = pd.DataFrame(
        [
            {
                "id": 1,
                "alert_date": "2026-09-25",
                "store_id": "S1",
                "sku_id": "K1",
                "outcome": "Item found on shelf (false alert)",
                "follow_up_needed": 0,
                "action_taken": "No further action (false alert / delisted)",
                "inspector": "Sam",
                "created_at": "2026-09-25T09:00:00",
            },
            {
                "id": 2,
                "alert_date": "2026-09-20",
                "store_id": "S1",
                "sku_id": "K1",
                "outcome": "Could not inspect",
                "follow_up_needed": 0,
                "action_taken": None,
                "inspector": None,
                "created_at": "2026-09-20T09:00:00",
            },
        ]
    )
    info = recent_check(audits, "S1", "K1", "2026-09-30", lookback_days=RECENT_CHECK_DAYS)
    assert info is not None
    assert info["alert_date"] == "2026-09-25"
    assert info["done_by"] == "Sam"
    assert "Recently checked" in info["label"]
    # Outside window
    assert recent_check(audits, "S1", "K1", "2026-10-20", lookback_days=7) is None
    # Other SKU
    assert recent_check(audits, "S1", "K9", "2026-09-30") is None
