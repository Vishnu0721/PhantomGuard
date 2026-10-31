"""Unit tests for protect8 fill, relative features, conditioned short-zero, feature tail swap."""

from __future__ import annotations

import pandas as pd

from src.protect8_fill import protect8_set_mismatches, protect_head_fill
from src.relative_features import add_relative_features, apply_relative_fill_scores
from src.silence_gate import apply_fill_score_adjustments
from src.tail_swap import feature_limited_tail_swap


def test_protect_head_fill_freezes_top8():
    day = pd.Timestamp("2026-07-15")
    alerts = pd.DataFrame(
        [{"date": day, "store_id": "S1", "sku_id": f"H{i}", "rank": i, "risk_score": 99 - i} for i in range(1, 21)]
    )
    cand = pd.DataFrame(
        [
            {"date": day, "store_id": "S1", "sku_id": f"C{i}", "risk_score": 100 - i}
            for i in range(30)
        ]
    )
    out = protect_head_fill(alerts, cand, protect_k=8, top_k=20)
    assert list(out.loc[out["rank"] <= 8, "sku_id"]) == [f"H{i}" for i in range(1, 9)]
    assert protect8_set_mismatches(alerts, out) == 0
    assert len(out) == 20


def test_conditioned_short_zero_demotes_quiet_noise_only():
    df = pd.DataFrame(
        {
            "risk_score": [80.0, 80.0, 80.0],
            "store_zero_share": [0.1, 0.1, 0.1],
            "zero_streak": [1, 1, 6],
            "surprise": [0.2, 1.2, 0.2],
            "peer_ratio_7": [0.4, 0.4, 0.4],
            "expected_units_in_streak": [0.5, 0.5, 0.5],
        }
    )
    out = apply_fill_score_adjustments(
        df,
        {
            "enabled": True,
            "open_silence_boost": {"enabled": False},
            "short_streak_demote": {"enabled": False},
            "conditioned_short_zero": {
                "enabled": True,
                "max_streak": 2,
                "max_surprise": 0.55,
                "max_peer_ratio": 0.85,
                "max_expected_units_in_streak": 1.5,
                "score_mult": 0.78,
            },
        },
    )
    # row0: short+low surprise+quiet peers+low expected → demoted
    # row1: short but high surprise → kept
    # row2: long streak → kept
    assert out.loc[0, "risk_score"] < out.loc[1, "risk_score"]
    assert out.loc[0, "risk_score"] < out.loc[2, "risk_score"]


def test_relative_features_store_day_deltas():
    day = pd.Timestamp("2026-07-15")
    df = pd.DataFrame(
        {
            "date": [day, day],
            "store_id": ["S1", "S1"],
            "sku_id": ["A", "B"],
            "risk_score": [60.0, 80.0],
            "surprise": [0.5, 1.5],
            "zero_streak": [2, 8],
            "base_rate": [1.0, 1.0],
            "peer_ratio_7": [0.5, 1.2],
            "expected_units_in_streak": [1.0, 4.0],
        }
    )
    out = add_relative_features(df)
    assert out.loc[1, "surprise_vs_store_day_median"] > out.loc[0, "surprise_vs_store_day_median"]
    adj = apply_relative_fill_scores(df, {"fill_blend": {"enabled": True}})
    assert adj.loc[1, "risk_score"] > adj.loc[0, "risk_score"]


def test_feature_tail_swap_caps_and_margins():
    day = pd.Timestamp("2026-07-15")
    alerts = pd.DataFrame(
        [
            {
                "date": day,
                "store_id": "S1",
                "sku_id": f"H{i}",
                "rank": i,
                "risk_score": 90 - i,
                "zero_streak": 1 if i > 8 else 10,
                "surprise": 0.2 if i > 8 else 2.0,
            }
            for i in range(1, 21)
        ]
    )
    # Challengers with stronger surprise/streak
    cand = pd.DataFrame(
        [
            {
                "date": day,
                "store_id": "S1",
                "sku_id": f"C{i}",
                "risk_score": 70 - i * 0.1,
                "rank": 20 + i,
                "zero_streak": 5,
                "surprise": 1.5,
            }
            for i in range(1, 15)
        ]
    )
    out, meta = feature_limited_tail_swap(
        alerts,
        cand,
        {"max_swaps_per_store_day": 2, "min_surprise_margin": 0.15, "min_streak_margin": 1},
    )
    assert meta["n_swaps"] <= 2
    assert protect8_set_mismatches(alerts, out) == 0
    assert set(out.loc[out["rank"] <= 8, "sku_id"]) == {f"H{i}" for i in range(1, 9)}
