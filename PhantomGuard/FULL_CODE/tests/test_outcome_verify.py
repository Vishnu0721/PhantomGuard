"""Phase C — post-check labels and recurrence (no panel I/O)."""

from __future__ import annotations

import pandas as pd

from src.outcome_verify import (
    LABEL_INSUFFICIENT,
    LABEL_QUIET,
    LABEL_RECHECK,
    LABEL_RECOVERING,
    enrich_audit_outcomes,
    find_recurrences,
    label_post_check,
    summarize_post_check_signals,
)


def test_label_recovering_and_quiet():
    r = label_post_check(actual_units=8, expected_units=10, n_days=7, n_observed=5, n_missing=2)
    assert r["label"] == LABEL_RECOVERING
    assert "hypothesis" in r["hypothesis_note"].lower() or "not proof" in r["hypothesis_note"].lower()

    q = label_post_check(actual_units=1, expected_units=10, n_days=7, n_observed=5, n_missing=2)
    assert q["label"] == LABEL_QUIET


def test_label_insufficient_when_missing_or_tiny_expected():
    assert (
        label_post_check(actual_units=0, expected_units=10, n_days=7, n_observed=1, n_missing=6)["label"]
        == LABEL_INSUFFICIENT
    )
    assert (
        label_post_check(actual_units=0.5, expected_units=1.0, n_days=7, n_observed=5, n_missing=2)["label"]
        == LABEL_INSUFFICIENT
    )


def test_label_recheck_overrides_sales():
    r = label_post_check(
        actual_units=10,
        expected_units=10,
        n_days=7,
        n_observed=5,
        n_missing=2,
        follow_up_needed=True,
    )
    assert r["label"] == LABEL_RECHECK
    r2 = label_post_check(
        actual_units=10,
        expected_units=10,
        n_days=7,
        n_observed=5,
        n_missing=2,
        recurred=True,
    )
    assert r2["label"] == LABEL_RECHECK


def test_find_recurrences_after_confirmed():
    audits = pd.DataFrame(
        [
            {
                "id": 1,
                "alert_date": "2026-09-10",
                "store_id": "S1",
                "sku_id": "K1",
                "outcome": "Confirmed phantom - shelf empty",
            },
            {
                "id": 2,
                "alert_date": "2026-09-10",
                "store_id": "S1",
                "sku_id": "K2",
                "outcome": "Item found on shelf (false alert)",
            },
        ]
    )
    alerts = pd.DataFrame(
        [
            {"date": "2026-09-12", "store_id": "S1", "sku_id": "K1", "product_name": "A"},
            {"date": "2026-09-20", "store_id": "S1", "sku_id": "K2", "product_name": "B"},
        ]
    )
    out = find_recurrences(audits, alerts, within_days=14)
    assert len(out) == 1
    assert out.iloc[0]["sku_id"] == "K1"
    assert out.iloc[0]["days_after"] == 2


def test_enrich_and_summarize():
    audits = pd.DataFrame(
        [
            {
                "store_id": "S1",
                "sku_id": "K1",
                "alert_date": "2026-09-01",
                "outcome": "Confirmed phantom - shelf empty",
                "follow_up_needed": 0,
            },
        ]
    )
    post = pd.DataFrame(
        [
            {
                "store_id": "S1",
                "sku_id": "K1",
                "alert_date": "2026-09-01",
                "actual_units": 1.0,
                "expected_units": 12.0,
                "n_days": 7,
                "n_observed": 5,
                "n_missing": 2,
                "on_hand_end": 3.0,
            },
        ]
    )
    en = enrich_audit_outcomes(audits, post, recurred_keys=set())
    assert en.iloc[0]["label"] == LABEL_QUIET
    summary = summarize_post_check_signals(en)
    assert summary["available"]
    assert summary["n_quiet"] == 1
