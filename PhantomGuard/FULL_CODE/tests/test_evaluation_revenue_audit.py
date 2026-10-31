from __future__ import annotations

import pandas as pd
import pytest

from src.audit_service import ACTIONS, OUTCOMES, AuditStore
from src.evaluation import metrics_from_alerts
from src.revenue_estimation import add_revenue_columns, dedupe_incidents, summarize, summarize_verified_impact


def _d(s):
    return pd.Timestamp(s)


def test_precision_recall_and_event_metrics():
    alerts = pd.DataFrame(
        {
            "date": [_d("2025-01-02")] * 2 + [_d("2025-01-03")] * 2,
            "store_id": ["S1", "S1", "S1", "S1"],
            "sku_id": ["A", "B", "A", "C"],
            "rank": [1, 2, 1, 2],
            "score": [3, 2, 3, 1],
        }
    )
    truth = pd.DataFrame(
        {
            "date": [_d("2025-01-01"), _d("2025-01-02"), _d("2025-01-03"), _d("2025-01-03")],
            "store_id": ["S1"] * 4,
            "sku_id": ["A", "A", "A", "Z"],
        }
    )
    m = metrics_from_alerts(alerts, truth, None, k=20)
    assert m["hits"] == 2
    assert m["precision_at_k_per_prediction_count"] == pytest.approx(0.5)
    assert m["precision_at_k_fixed_k"] == pytest.approx(1 / 20)
    assert m["recall_at_k"] == pytest.approx(0.5)
    assert m["episodes"] == 2  # A (3 days) and Z (1 day)
    assert m["event_recall"] == pytest.approx(0.5)
    assert m["detection_delay_median_days"] == pytest.approx(1.0)  # A started 01-01, first flagged 01-02
    assert m["episode_length_mean_days"] == pytest.approx(2.0)  # A 3 days, Z 1 day
    assert m["detected_episode_length_mean_days"] == pytest.approx(3.0)
    assert m["detection_day_mean"] == pytest.approx(2.0)  # flagged on A's 2nd day
    assert m["phantom_days_after_first_flag"] == 1  # only 01-03 follows the first flag


def test_ceiling_metric_with_candidates():
    cands = pd.DataFrame(
        {"date": [_d("2025-01-01")] * 3, "store_id": ["S1"] * 3, "sku_id": ["A", "B", "C"], "score": [1.0, 2.0, 3.0]}
    )
    alerts = cands.sort_values("score", ascending=False).head(2).assign(rank=[1, 2])
    truth = pd.DataFrame({"date": [_d("2025-01-01")], "store_id": ["S1"], "sku_id": ["A"]})
    m = metrics_from_alerts(alerts, truth, cands, k=2)
    assert m["precision_at_k_ceiling"] == pytest.approx(0.5)
    assert m["pr_auc_candidates"] == pytest.approx(1 / 3)


def test_random_baseline_expected_precision():
    from src.evaluation import random_baseline

    d = _d("2025-01-01")
    sub = pd.DataFrame(
        {
            "date": [d] * 10,
            "store_id": ["S1"] * 10,
            "sku_id": list("ABCDEFGHIJ"),
            "candidate": [True] * 4 + [False] * 6,
            "on_hand": [5] * 10,
            "est_value_missed": [1.0] * 10,
            "velocity_band": ["fast"] * 10,
        }
    )
    truth = pd.DataFrame({"date": [d], "store_id": ["S1"], "sku_id": ["A"]})
    m = random_baseline(sub, truth, k=2)
    assert m["precision_at_k_per_prediction_count"] == pytest.approx(1 / 4)  # 1 phantom among 4 candidates
    assert m["precision_at_k_fixed_k"] == pytest.approx(1 / 4)
    assert m["precision_random_in_stock"] == pytest.approx(1 / 10)  # 1 phantom among 10 stocked items
    assert m["alerts"] == 2 and set(m["by_store"]) == {"S1"}


def test_per_store_metrics_split_by_store():
    from src.evaluation import per_store_metrics

    d = _d("2025-01-01")
    alerts = pd.DataFrame(
        {"date": [d] * 4, "store_id": ["S1", "S1", "S2", "S2"], "sku_id": ["A", "B", "A", "B"], "rank": [1, 2, 1, 2]}
    )
    truth = pd.DataFrame({"date": [d, d], "store_id": ["S1", "S2"], "sku_id": ["A", "C"]})
    out = per_store_metrics(alerts, truth, k=2)
    assert out["S1"]["precision_at_k_per_prediction_count"] == pytest.approx(0.5)
    assert out["S2"]["precision_at_k_per_prediction_count"] == pytest.approx(0.0)
    assert out["S2"]["recall_at_k"] == pytest.approx(0.0)


def _cfg():
    return {
        "revenue": {
            "forward_horizon_days": 7,
            "recovery_rate": 0.5,
            "inspection_minutes": 3,
            "staff_cost_per_hour": 150,
            "currency": "INR",
        }
    }


def test_revenue_formula_and_incident_dedup():
    a = pd.DataFrame(
        {
            "date": [_d("2025-01-02"), _d("2025-01-03"), _d("2025-01-03")],
            "store_id": ["S1", "S1", "S2"],
            "sku_id": ["A", "A", "A"],
            "streak_start_date": [_d("2025-01-01")] * 3,
            "unit_price": [100.0, 100.0, 100.0],
            "expected_units": [2.0, 2.0, 1.0],
            "base_rate": [2.0, 2.0, 1.0],
            "expected_units_in_streak": [4.0, 6.0, 3.0],
        }
    )
    a = add_revenue_columns(a, _cfg())
    assert a["recoverable_next_h"].iloc[0] == pytest.approx(2 * 7 * 100 * 0.5)
    assert a["inspection_cost"].iloc[0] == pytest.approx(7.5)
    inc = dedupe_incidents(a)
    assert len(inc) == 2
    s = summarize(a, _cfg())
    assert s["unique_incidents"] == 2
    assert s["estimated_value_missed_to_date"] == pytest.approx(600 + 300)  # latest row of each incident
    assert s["inspection_hours"] == pytest.approx(3 * 3 / 60)


def _rec(db, **kw):
    kw.setdefault("inspector", "Tester")
    kw.setdefault("inspector_user_id", "user-test-1")
    return db.record(**kw)


def test_audit_store_roundtrip(tmp_path):
    db = AuditStore(tmp_path / "a.db")
    _rec(
        db,
        alert_date="2025-01-02",
        store_id="S1",
        sku_id="A",
        outcome=OUTCOMES[0],
        alert_rank=1,
        risk_score=90,
        action_taken=ACTIONS[1],
        follow_up_needed=True,
    )
    _rec(db, alert_date="2025-01-02", store_id="S1", sku_id="B", outcome=OUTCOMES[1], action_taken=ACTIONS[4])
    _rec(db, alert_date="2025-01-02", store_id="S1", sku_id="C", outcome="Could not inspect")
    _rec(db, alert_date="2025-01-02", store_id="S1", sku_id="B", outcome=OUTCOMES[0])  # correction
    s = db.summary()
    assert s["audits"] == 3 and s["inspected"] == 2 and s["confirmed"] == 2
    assert s["audit_precision"] == pytest.approx(1.0)
    assert s["follow_up_needed"] == 1
    latest = db.latest_per_alert()
    assert latest.loc[latest["sku_id"] == "A", "action_taken"].iloc[0] == ACTIONS[1]
    out = pd.read_csv(db.export_training_labels(tmp_path / "labels.csv"))
    assert set(out["sku_id"]) == {"A", "B"} and out["is_phantom"].tolist() == [1, 1]


def test_audit_store_migrates_old_db(tmp_path):
    """Existing DBs without Phase-1 columns still open and accept new fields."""
    import sqlite3

    path = tmp_path / "old.db"
    with sqlite3.connect(path) as con:
        con.executescript(
            "CREATE TABLE audits (id INTEGER PRIMARY KEY AUTOINCREMENT, created_at TEXT, alert_date TEXT, "
            "store_id TEXT, sku_id TEXT, alert_rank INTEGER, risk_score REAL, detector TEXT, model_version TEXT, "
            "outcome TEXT, units_found INTEGER, corrected_on_hand INTEGER, inspector TEXT, notes TEXT, "
            "is_synthetic INTEGER NOT NULL DEFAULT 0);"
        )
        con.execute(
            "INSERT INTO audits (created_at, alert_date, store_id, sku_id, outcome, is_synthetic) "
            "VALUES ('2025-01-01T00:00:00','2025-01-01','S1','A',?,0)",
            (OUTCOMES[0],),
        )
    db = AuditStore(path)
    rid = _rec(
        db,
        alert_date="2025-01-02",
        store_id="S1",
        sku_id="B",
        outcome=OUTCOMES[1],
        action_taken=ACTIONS[0],
        follow_up_needed=False,
    )
    assert rid >= 1
    assert "action_taken" in db.all().columns


def test_verified_impact_requires_counts_and_never_invents_zero():
    audits = pd.DataFrame(
        {
            "alert_date": ["2025-01-02", "2025-01-02", "2025-01-02"],
            "store_id": ["S1", "S1", "S1"],
            "sku_id": ["A", "B", "C"],
            "outcome": [OUTCOMES[0], OUTCOMES[0], OUTCOMES[1]],
            "units_found": [2, None, 5],
            "corrected_on_hand": [None, None, None],
            "follow_up_needed": [1, 0, 0],
            "action_taken": [ACTIONS[1], None, ACTIONS[4]],
        }
    )
    alerts = pd.DataFrame(
        {
            "store_id": ["S1", "S1", "S1"],
            "sku_id": ["A", "B", "C"],
            "on_hand": [10, 8, 5],
            "unit_price": [20.0, 50.0, 10.0],
            "product_name": ["Aa", "Bb", "Cc"],
        }
    )
    out = summarize_verified_impact(audits, alerts)
    assert out["available"] is True
    assert out["n_with_count"] == 2  # B skipped — no count
    assert out["confirmed_gap_total"] == pytest.approx((10 - 2) * 20 + (5 - 5) * 10)
    empty = summarize_verified_impact(pd.DataFrame(), alerts)
    assert empty["available"] is False


def test_audit_store_rejects_bad_input(tmp_path):
    db = AuditStore(tmp_path / "a.db")
    with pytest.raises(ValueError):
        _rec(db, alert_date="2025-01-02", store_id="S1", sku_id="A", outcome="made up")
    with pytest.raises(ValueError):
        _rec(db, alert_date="2025-01-02", store_id="S1", sku_id="A", outcome=OUTCOMES[0], units_found=-1)
    with pytest.raises(ValueError):
        _rec(db, alert_date="2025-01-02", store_id="S1", sku_id="A", outcome=OUTCOMES[0], action_taken="made up")
    with pytest.raises(PermissionError):
        db.record(
            alert_date="2025-01-02", store_id="S1", sku_id="A", outcome=OUTCOMES[0], inspector="Anon"
        )  # missing inspector_user_id
    # SQL-looking text is stored verbatim, not executed
    _rec(db, alert_date="2025-01-02", store_id="S1", sku_id="A'; DROP TABLE audits;--", outcome=OUTCOMES[0])
    assert len(db.all()) == 1
