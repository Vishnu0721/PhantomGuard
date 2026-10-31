"""Count Budget Optimizer B0–B3 — advisory labor plan (ops-only)."""

from __future__ import annotations

import pandas as pd

from src.count_budget import (
    build_store_day_plan,
    candidate_priority_score,
    count_budget_enabled,
    minutes_per_check,
    plan_to_dataframe,
    planned_vs_done,
    trust_decay_factor,
)

CFG = {
    "innovations": {
        "count_budget": {
            "enabled": True,
            "affects_ranking": False,
            "affects_submission": False,
            "default_budget_minutes": 60,
            "minutes_per_sku": 3.0,
            "travel_pad_minutes": 0.5,
            "count_now_ranks": 5,
            "trust_half_life_days": 7,
            "min_budget_minutes": 15,
            "max_budget_minutes": 180,
            "policy_version": "count-budget-1",
        }
    }
}


def _alerts(n: int = 20, store: str = "S1", day: str = "2026-06-01") -> pd.DataFrame:
    rows = []
    for i in range(1, n + 1):
        rows.append(
            {
                "date": pd.Timestamp(day),
                "store_id": store,
                "sku_id": f"SKU{i:02d}",
                "product_name": f"Product {i}",
                "rank": i,
                "risk_score": 95.0 - i,
                "on_hand": 10,
                "unit_price": 100.0,
                "recoverable_next_h": 500.0 - 10 * i,
            }
        )
    return pd.DataFrame(rows)


def test_enabled_rejects_ranking_flags():
    assert count_budget_enabled(CFG) is True
    bad = {"innovations": {"count_budget": {"enabled": True, "affects_ranking": True}}}
    assert count_budget_enabled(bad) is False
    assert count_budget_enabled({"innovations": {"count_budget": {"enabled": False}}}) is False


def test_trust_decay_and_minutes():
    assert trust_decay_factor(None) == 1.0
    assert trust_decay_factor(0) < trust_decay_factor(14)
    assert minutes_per_check(CFG) == 3.5


def test_must_include_count_now_and_budget_cap():
    alerts = _alerts(20)
    # 60 min / 3.5 ≈ 17 slots; Top-5 always in
    plan = build_store_day_plan(
        alerts,
        store_id="S1",
        day="2026-06-01",
        budget_minutes=60,
        audits=None,
        cfg=CFG,
    )
    assert plan["affects_ranking"] is False
    assert plan["affects_submission"] is False
    assert plan["n_count_now_included"] == 5
    assert plan["count_now_coverage"] == 1.0
    included_ranks = {x["rank"] for x in plan["included"]}
    assert {1, 2, 3, 4, 5}.issubset(included_ranks)
    assert plan["n_included"] <= 18  # 60/3.5 ≈ 17.1 → 17, plus possible overrun only from must
    assert plan["minutes_used"] <= 60 + 3.5 * 5  # must may overrun if budget tiny
    assert plan["n_included"] + len(plan["excluded"]) == 20
    assert all(x["reason"] for x in plan["included"])
    assert all(x["reason"] for x in plan["excluded"])


def test_tiny_budget_still_includes_count_now_with_overrun():
    alerts = _alerts(10)
    plan = build_store_day_plan(
        alerts,
        store_id="S1",
        day="2026-06-01",
        budget_minutes=15,  # clipped min; still < 5*3.5
        audits=None,
        cfg=CFG,
    )
    assert plan["n_count_now_included"] == 5
    assert plan["minutes_overrun"] > 0
    assert plan["n_included"] == 5  # only must-include fits after overrun


def test_recent_audit_lowers_score_vs_never():
    row = {
        "risk_score": 80,
        "recoverable_next_h": 1000,
        "rank": 10,
    }
    never = candidate_priority_score(row, days_since=None, cfg=CFG)
    recent = candidate_priority_score(row, days_since=0, cfg=CFG)
    assert never > recent


def test_planned_vs_done():
    alerts = _alerts(8)
    plan = build_store_day_plan(
        alerts,
        store_id="S1",
        day="2026-06-01",
        budget_minutes=60,
        audits=None,
        cfg=CFG,
    )
    audits = pd.DataFrame(
        [
            {"alert_date": "2026-06-01", "store_id": "S1", "sku_id": "SKU01", "outcome": "ok"},
            {"alert_date": "2026-06-01", "store_id": "S1", "sku_id": "SKU02", "outcome": "ok"},
            {"alert_date": "2026-06-01", "store_id": "S1", "sku_id": "SKU99", "outcome": "ok"},
        ]
    )
    m = planned_vs_done(plan, audits)
    assert m["available"] is True
    assert m["n_planned_and_done"] == 2
    assert m["coverage"] is not None
    assert m["count_now_done"] == 2


def test_plan_to_dataframe_and_export_cols():
    plan = build_store_day_plan(
        _alerts(6),
        store_id="S1",
        day="2026-06-01",
        budget_minutes=30,
        cfg=CFG,
    )
    df = plan_to_dataframe(plan)
    assert len(df) == 6
    assert "included" in df.columns
    assert "priority_score" in df.columns


def test_innovation_metrics_count_budget():
    from src.innovation_metrics import measure_innovation_day

    alerts = _alerts(5)
    supply = pd.DataFrame()
    report = measure_innovation_day(
        day="2026-06-01",
        alerts=alerts,
        supply=supply,
        audits=None,
        cfg=CFG,
        official_p20=0.792054,
        count_budget_summary={
            "n_planned": 5,
            "n_planned_and_done": 2,
            "coverage": 0.4,
            "count_now_coverage": 1.0,
            "count_now_done_coverage": 0.4,
            "minutes_used": 17.5,
            "budget_minutes": 60,
        },
    )
    assert report["count_budget"]["available"] is True
    assert report["guardrails"]["count_budget_affects_ranking"] is False
    assert report["official_p20_locked"] == 0.792054
