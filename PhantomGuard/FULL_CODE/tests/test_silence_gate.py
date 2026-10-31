"""P1–P4 silence / pad ranking helpers (no ranking side effects unless called)."""

from __future__ import annotations

import pandas as pd

from src.silence_gate import (
    apply_fill_score_adjustments,
    build_silence_aware_top_k,
    open_day_silence_strength,
    store_silent_mask,
)


def test_store_silent_mask():
    df = pd.DataFrame({"store_zero_share": [0.2, 0.85, None]})
    m = store_silent_mask(df, threshold=0.7)
    assert list(m) == [False, True, False]


def test_store_silent_mask_list_tier():
    df = pd.DataFrame(
        {
            "store_zero_share": [0.1, 0.1],
            "list_tier": ["strata_safe", "closure_pad"],
        }
    )
    m = store_silent_mask(df, threshold=0.7)
    assert list(m) == [False, True]


def test_short_streak_demote():
    df = pd.DataFrame(
        {
            "risk_score": [80.0, 80.0, 80.0],
            "store_zero_share": [0.1, 0.1, 0.1],
            "zero_streak": [1, 6, 1],
            "base_rate": [1.0, 1.0, 1.0],
            "surprise": [0.3, 0.3, 0.9],
            "peer_ratio_7": [0.9, 0.9, 0.9],
        }
    )
    out = apply_fill_score_adjustments(
        df,
        {
            "enabled": True,
            "open_silence_boost": {"enabled": False},
            "short_streak_demote": {
                "enabled": True,
                "max_streak": 2,
                "score_mult": 0.82,
                "max_surprise": 0.55,
            },
        },
    )
    # short + low surprise demoted; long streak held; short + high surprise less demoted
    assert out.loc[0, "risk_score"] < out.loc[1, "risk_score"]
    assert out.loc[0, "risk_score"] < out.loc[2, "risk_score"]


def test_open_day_silence_strength_orders():
    df = pd.DataFrame(
        {
            "zero_streak": [2, 8],
            "base_rate": [1.0, 1.0],
        }
    )
    s = open_day_silence_strength(df)
    assert s[1] > s[0]


def test_silent_rows_demoted_in_fill_scores():
    df = pd.DataFrame(
        {
            "risk_score": [80.0, 80.0],
            "store_zero_share": [0.2, 0.9],
            "zero_streak": [5, 5],
            "base_rate": [1.0, 1.0],
            "peer_ratio_7": [0.8, 0.1],
        }
    )
    out = apply_fill_score_adjustments(df, {"enabled": True, "silent_score_mult": 0.5})
    assert out.loc[1, "risk_score"] < out.loc[0, "risk_score"]


def test_build_protects_head_and_caps_silent_fill():
    day = pd.Timestamp("2026-07-15")
    alerts = pd.DataFrame(
        [{"date": day, "store_id": "S1", "sku_id": f"H{i}", "rank": i, "risk_score": 99 - i} for i in range(1, 9)]
    )
    # Many silent candidates with high raw scores + a few open ones
    cand_rows = []
    for i in range(20):
        cand_rows.append(
            {
                "date": day,
                "store_id": "S1",
                "sku_id": f"Z{i}",
                "risk_score": 90 - i,
                "store_zero_share": 0.95,
                "zero_streak": 10,
                "base_rate": 0.2,
                "peer_ratio_7": 0.1,
            }
        )
    for i in range(5):
        cand_rows.append(
            {
                "date": day,
                "store_id": "S1",
                "sku_id": f"O{i}",
                "risk_score": 50 - i,
                "store_zero_share": 0.1,
                "zero_streak": 6,
                "base_rate": 1.5,
                "peer_ratio_7": 0.8,
            }
        )
    cand = pd.DataFrame(cand_rows)
    out = build_silence_aware_top_k(
        alerts,
        cand,
        {
            "protect_k": 8,
            "top_k": 20,
            "max_pad_slots": 2,
            "silent_share_threshold": 0.7,
            "silent_score_mult": 0.55,
        },
    )
    assert set(out.loc[out["rank"] <= 8, "sku_id"]) == {f"H{i}" for i in range(1, 9)}
    # Open SKUs should appear in the fill before flooding with silent
    fill = out[out["rank"] > 8]
    assert fill["sku_id"].astype(str).str.startswith("O").any()
    silent_fill = fill[pd.to_numeric(fill["store_zero_share"], errors="coerce") >= 0.7]
    assert len(silent_fill) <= 2
