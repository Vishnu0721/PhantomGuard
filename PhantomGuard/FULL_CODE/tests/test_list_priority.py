"""Phase 1–2 list priority — multipliers only; no label I/O."""

from __future__ import annotations

import pandas as pd

from src.list_priority import apply_list_priority, priority_multipliers
from src.ranking import rank_top_k

CFG_ON = {
    "enabled": True,
    "early_urgency": {
        "enabled": True,
        "max_streak_days": 2,
        "min_base_rate": 1.0,
        "min_surprise": 2.0,
        "velocity_bands": ["fast"],
        "score_mult": 1.15,
    },
    "promo_boost": {"enabled": True, "min_promo_days_in_streak": 2, "score_mult": 1.15},
    "slow_demote": {
        "enabled": True,
        "velocity_band": "slow",
        "max_surprise": 1.5,
        "max_streak_days": 10,
        "score_mult": 0.70,
    },
}


def _row(**kw):
    base = {
        "zero_streak": 2,
        "surprise": 3.0,
        "base_rate": 2.0,
        "velocity_band": "fast",
        "promo_days_in_streak": 0,
        "score": 10.0,
        "risk_score": 50.0,
    }
    base.update(kw)
    return base


def test_disabled_is_identity():
    df = pd.DataFrame([_row()])
    m = priority_multipliers(df, {"enabled": False})
    assert list(m) == [1.0]


def test_early_urgency_boosts_fast_short_streak():
    df = pd.DataFrame([_row(velocity_band="fast", zero_streak=2, base_rate=2.0, surprise=3.0)])
    m = priority_multipliers(df, CFG_ON)
    assert m[0] == 1.15


def test_slow_demote_does_not_hard_ban():
    df = pd.DataFrame([_row(velocity_band="slow", surprise=0.5, zero_streak=5, base_rate=0.1)])
    m = priority_multipliers(df, CFG_ON)
    assert 0 < m[0] < 1.0


def test_long_slow_silence_not_demoted():
    df = pd.DataFrame([_row(velocity_band="slow", surprise=0.5, zero_streak=20)])
    m = priority_multipliers(df, CFG_ON)
    assert m[0] == 1.0


def test_promo_boost_stacks_softly():
    # medium band → no early boost; promo alone
    df = pd.DataFrame([_row(promo_days_in_streak=2, velocity_band="medium", zero_streak=2)])
    m = priority_multipliers(df, CFG_ON)
    assert abs(m[0] - 1.15) < 1e-9


def test_apply_scales_score_and_clips_risk():
    df = pd.DataFrame([_row(score=10.0, risk_score=80.0)])
    out = apply_list_priority(df, CFG_ON)
    assert out["score"].iloc[0] > 10.0
    assert out["risk_score"].iloc[0] <= 100.0


def test_rank_top_k_respects_priority_cfg():
    """Slow row has slightly higher raw score; early-urgency should still promote FAST."""
    rows = [
        {
            "date": pd.Timestamp("2026-07-01"),
            "store_id": "S1",
            "sku_id": "SLOW",
            "candidate": True,
            "score_x": 11.0,
            "risk_x": 55.0,
            "zero_streak": 5,
            "surprise": 0.4,
            "base_rate": 0.1,
            "velocity_band": "slow",
            "promo_days_in_streak": 0,
            "peer_ratio_7": 1.0,
            "store_zero_share": 0.0,
            "est_value_missed": 0.0,
        },
        {
            "date": pd.Timestamp("2026-07-01"),
            "store_id": "S1",
            "sku_id": "FAST",
            "candidate": True,
            "score_x": 10.0,
            "risk_x": 50.0,
            "zero_streak": 2,
            "surprise": 3.0,
            "base_rate": 2.0,
            "velocity_band": "fast",
            "promo_days_in_streak": 0,
            "peer_ratio_7": 1.0,
            "store_zero_share": 0.0,
            "est_value_missed": 0.0,
        },
    ]
    df = pd.DataFrame(rows)
    off = rank_top_k(df, "x", k=2, fill_short_lists=False, list_priority_cfg={"enabled": False})
    on = rank_top_k(df, "x", k=2, fill_short_lists=False, list_priority_cfg=CFG_ON)
    assert off.iloc[0]["sku_id"] == "SLOW"
    # FAST: 10 * 1.15 = 11.5; SLOW: 11 * 0.70 = 7.7 → FAST first
    assert on.iloc[0]["sku_id"] == "FAST"
