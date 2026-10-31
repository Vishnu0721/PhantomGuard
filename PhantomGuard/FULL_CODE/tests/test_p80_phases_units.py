"""Unit tests for phase 0–2 helpers (no full evaluate)."""

from __future__ import annotations

import pandas as pd

from src.injection_labels import attach_injection_labels
from src.pairwise_tail import build_pairwise_training_rows, train_pairwise_model
from src.relative_features import add_relative_features
from src.stage2_ranker import prepare_stage2_frame


def test_attach_injection_labels():
    ep = pd.DataFrame(
        {
            "window": ["train"],
            "store_id": ["S1"],
            "sku_id": ["A"],
            "start_date": [pd.Timestamp("2026-01-01")],
            "end_date": [pd.Timestamp("2026-01-03")],
        }
    )
    df = pd.DataFrame(
        {
            "date": pd.to_datetime(["2026-01-02", "2026-01-05"]),
            "store_id": ["S1", "S1"],
            "sku_id": ["A", "A"],
        }
    )
    out = attach_injection_labels(df, ep, windows={"train"})
    assert list(out["inj_label"]) == [1, 0]


def test_pairwise_train_smoke():
    day = pd.Timestamp("2026-01-10")
    rows = []
    for i in range(1, 31):
        # Mix: some FP in 9-20, some TP in 21-40, some TP in-list, some FP outside
        if i in (12, 13):
            inj = 1
        elif i <= 20:
            inj = 0
        elif i in (22, 23, 24):
            inj = 1
        else:
            inj = 0
        rows.append(
            {
                "date": day,
                "store_id": "S1",
                "sku_id": f"K{i}",
                "cand_rank": i,
                "risk_score": 100 - i,
                "surprise": 0.2 if inj == 0 else 1.5,
                "zero_streak": 1 if inj == 0 else 5,
                "base_rate": 1.0,
                "expected_units_in_streak": 1.0,
                "peer_ratio_7": 0.5,
                "inj_label": inj,
            }
        )
    df = pd.DataFrame(rows)
    X, y, cols = build_pairwise_training_rows(df)
    assert len(y) > 0
    assert len(cols) >= 3
    model = train_pairwise_model(X, y)
    assert hasattr(model, "predict_proba")


def test_stage2_prepare_has_relatives():
    day = pd.Timestamp("2026-01-10")
    df = pd.DataFrame(
        {
            "date": [day, day],
            "store_id": ["S1", "S1"],
            "sku_id": ["A", "B"],
            "risk_score": [50.0, 80.0],
            "surprise": [0.5, 1.5],
            "zero_streak": [2, 8],
            "base_rate": [1.0, 1.0],
            "peer_ratio_7": [0.5, 1.2],
            "expected_units_in_streak": [1.0, 3.0],
        }
    )
    out, cols = prepare_stage2_frame(df)
    assert "streak_vs_expected_gap" in out.columns
    assert "surprise_vs_store_day_median" in cols
