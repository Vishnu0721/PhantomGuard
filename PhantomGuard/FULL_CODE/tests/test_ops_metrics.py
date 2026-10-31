"""Phase 4 ops metrics from audits."""

from __future__ import annotations

import pandas as pd

from src.ops_metrics import summarize_ops_value


def test_empty_audits_honest():
    out = summarize_ops_value(pd.DataFrame())
    assert out["available"] is False
    assert out["n_audits"] == 0


def test_confirmed_and_false_alarm_and_latency():
    audits = pd.DataFrame(
        [
            {
                "id": 1,
                "alert_date": "2026-07-01",
                "store_id": "S1",
                "sku_id": "A",
                "outcome": "Confirmed phantom - shelf empty",
                "created_at": "2026-07-02T10:00:00",
                "possible_cause_code": None,
            },
            {
                "id": 2,
                "alert_date": "2026-07-01",
                "store_id": "S1",
                "sku_id": "B",
                "outcome": "Item found on shelf (false alert)",
                "created_at": "2026-07-03T10:00:00",
            },
            {
                "id": 3,
                "alert_date": "2026-07-01",
                "store_id": "S2",
                "sku_id": "C",
                "outcome": "Could not inspect",
                "created_at": "2026-07-01T12:00:00",
            },
        ]
    )
    out = summarize_ops_value(audits)
    assert out["available"]
    assert out["confirmed"] == 1
    assert out["false_alarm"] == 1
    assert out["could_not_inspect"] == 1
    assert out["audit_precision"] == 0.5  # 1 confirmed / 2 actionable
    assert out["time_to_check"]["median_days"] == 1.0


def test_hint_calibration_joins_alerts():
    audits = pd.DataFrame(
        [
            {
                "id": 1,
                "alert_date": "2026-07-01",
                "store_id": "S1",
                "sku_id": "A",
                "outcome": "Confirmed phantom - shelf empty",
                "created_at": "2026-07-02T10:00:00",
            },
        ]
    )
    alerts = pd.DataFrame(
        [
            {"date": "2026-07-01", "store_id": "S1", "sku_id": "A", "possible_cause_code": "receiving_error"},
        ]
    )
    out = summarize_ops_value(audits, alerts=alerts)
    hint = out["hint_calibration"]
    assert hint["available"]
    assert hint["by_cause"][0]["cause_hint"] == "receiving_error"
    # WP1.2 — rates stay hidden until n ≥ HINT_MIN_N
    assert hint["by_cause"][0]["status"] == "insufficient"
    assert hint["by_cause"][0]["confirmed_rate"] is None
    assert "insufficient" in hint["by_cause"][0]["evidence_label"]
