"""Phase-1 alert clarity helpers — derived only from existing alert fields."""

from __future__ import annotations

import pandas as pd

from src.alert_clarity import (
    evidence_label,
    manager_brief,
    next_action,
    overview_why_bullets,
    short_reason,
    today_management_action,
)


def _row(**kw):
    base = {
        "reasons": "ZERO_STREAK: no sales for 12 days while the system shows 5 units in stock | "
        "PEERS_SELLING: the same SKU sold at 90% of its expected rate in other stores this week",
        "caveats": "",
        "possible_cause_code": "theft_or_damage",
        "possible_cause_label": "Theft or damage",
        "list_tier": "preferred",
        "zero_streak": 12,
        "on_hand": 5,
        "risk_score": 80,
    }
    base.update(kw)
    return base


def test_short_reason_uses_first_signal_not_full_blob():
    s = short_reason(_row())
    assert "12d" in s and "stock 5" in s
    assert "PEERS_SELLING" not in s
    assert len(s) < 100
    # Different numbers → different why (avoids identical table rows).
    s2 = short_reason(
        _row(
            zero_streak=3,
            on_hand=26,
            reasons="ZERO_STREAK: no sales for 3 days while the system shows 26 units in stock",
        )
    )
    assert s2 != s


def test_next_action_follows_cause_and_caveats():
    assert "shelf" in next_action(_row()).lower()
    assert "backroom" in next_action(_row(possible_cause_code="receiving_error")).lower()
    assert "supply" in next_action(_row(caveats="PEERS_ALSO_LOW: quiet")).lower()
    assert "silence" in next_action(_row(list_tier="closure_pad")).lower()


def test_evidence_chips():
    assert evidence_label(_row()) == "Peers selling"
    assert evidence_label(_row(reasons="ZERO_STREAK: x", caveats="STORE_WIDE_ZEROS: y")) == "Store-wide quiet"
    assert evidence_label(_row(list_tier="fill", reasons="ZERO_STREAK: x")) == "Fill slot"


def test_manager_brief_has_three_parts():
    b = manager_brief(_row())
    assert "12 day" in b["what_happened"]
    assert "unconfirmed" in b["suspected_cause"].lower()
    assert b["what_to_verify"]


def test_today_action_uses_real_counts():
    today = pd.DataFrame(
        [
            {"store_id": "S1", "risk_score": 80, "possible_cause_label": "Theft or damage"},
            {"store_id": "S1", "risk_score": 50, "possible_cause_label": "Theft or damage"},
            {"store_id": "S2", "risk_score": 90, "possible_cause_label": "Unclear - full check"},
        ]
    )
    msg = today_management_action(today, {"S1": "Alpha Store", "S2": "Beta"})
    assert "3 items" in msg
    assert "Alpha" in msg
    assert "probability" in msg.lower()
    assert today_management_action(pd.DataFrame()).startswith("No shelf-check")


def test_overview_why_bullets_honest_no_fake_spike():
    lines = overview_why_bullets(_row(peer_ratio_7=0.9, expected_units_in_streak=8))
    blob = " ".join(lines).lower()
    assert "12 day" in blob and "5 units" in blob
    assert "peer" in blob
    assert "not recorded yet" in blob or "physical" in blob
    assert "240%" not in blob and "sales spike" not in blob
    with_count = overview_why_bullets(
        _row(),
        {"available": True, "system_on_hand": 14.0, "physical_count": 12.0, "variance": 2.0},
    )
    assert any("variance +2" in x for x in with_count)
