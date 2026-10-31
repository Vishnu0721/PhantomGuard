"""Phase D — soft Sales Opportunities decisions (SQLite, no Streamlit)."""

from __future__ import annotations

import pytest

from src.opportunity_decisions import DECISIONS, OpportunityDecisionStore


def test_record_and_latest_for_as_of(tmp_path):
    db = OpportunityDecisionStore(tmp_path / "audit.db")
    rid = db.record(
        as_of_date="2026-09-30",
        store_id="S1",
        sku_id="K1",
        decision="Accepted",
        diagnosis_code="shelf_availability",
        diagnosis_label="Possible shelf-availability issue",
        lookback_days=7,
        manager="Alex",
        notes="Check shelf first",
    )
    assert rid >= 1
    db.record(
        as_of_date="2026-09-30",
        store_id="S1",
        sku_id="K1",
        decision="Deferred",
        manager="Alex",
    )
    latest = db.latest_for_as_of("2026-09-30")
    assert len(latest) == 1
    assert latest.iloc[0]["decision"] == "Deferred"
    assert latest.iloc[0]["manager"] == "Alex"


def test_rejects_unknown_decision(tmp_path):
    db = OpportunityDecisionStore(tmp_path / "audit.db")
    with pytest.raises(ValueError):
        db.record(as_of_date="2026-09-30", store_id="S1", sku_id="K1", decision="Approve")


def test_summary_counts(tmp_path):
    db = OpportunityDecisionStore(tmp_path / "audit.db")
    db.record(as_of_date="2026-09-30", store_id="S1", sku_id="K1", decision="Accepted")
    db.record(as_of_date="2026-09-30", store_id="S1", sku_id="K2", decision="Rejected")
    db.record(as_of_date="2026-09-30", store_id="S2", sku_id="K1", decision="Deferred")
    s = db.summary("2026-09-30")
    assert s["accepted"] == 1
    assert s["rejected"] == 1
    assert s["deferred"] == 1
    assert s["n"] == 3


def test_latest_any_across_dates(tmp_path):
    db = OpportunityDecisionStore(tmp_path / "audit.db")
    db.record(as_of_date="2026-09-01", store_id="S1", sku_id="K1", decision="Deferred")
    db.record(as_of_date="2026-09-30", store_id="S1", sku_id="K1", decision="Accepted", manager="Sam")
    hit = db.latest_any("S1", "K1")
    assert hit is not None
    assert hit["decision"] == "Accepted"
    assert hit["manager"] == "Sam"
    assert set(DECISIONS) == {"Accepted", "Deferred", "Rejected"}
