"""Phase 1A fp_demote — soft demotion of peers+frozen long streaks."""

from __future__ import annotations

import pandas as pd

from src.fp_demote import apply_fp_demote, fp_demote_multipliers
from src.quarantine import tag_alert_lanes

CFG = {
    "enabled": True,
    "min_peer_ratio_7": 0.85,
    "min_stock_unchanged_days": 10,
    "min_zero_streak": 10,
    "min_days_of_cover": 14,
    "velocity_bands": ["medium"],
    "score_mult": 0.90,
    "receipt_extra": {"enabled": False},
}


def test_fp_demote_hits_pattern_only():
    df = pd.DataFrame(
        {
            "peer_ratio_7": [0.9, 0.2, 0.9, 0.9],
            "stock_unchanged_days": [12, 12, 2, 12],
            "zero_streak": [12, 12, 12, 12],
            "days_of_cover": [20, 20, 20, 20],
            "velocity_band": ["medium", "medium", "medium", "fast"],
            "score": [100.0, 100.0, 100.0, 100.0],
            "risk_score": [50.0, 50.0, 50.0, 50.0],
        }
    )
    m = fp_demote_multipliers(df, CFG)
    assert abs(m[0] - 0.90) < 1e-9
    assert abs(m[1] - 1.0) < 1e-9  # low peer
    assert abs(m[2] - 1.0) < 1e-9  # not frozen long enough
    assert abs(m[3] - 1.0) < 1e-9  # fast excluded
    out = apply_fp_demote(df, CFG)
    assert abs(out.loc[0, "score"] - 90.0) < 1e-6


def test_fp_demote_disabled_noop():
    df = pd.DataFrame({"score": [10.0], "peer_ratio_7": [0.99], "stock_unchanged_days": [20], "zero_streak": [20]})
    out = apply_fp_demote(df, {"enabled": False})
    assert out is df


def test_quarantine_frozen_peers_display():
    alerts = pd.DataFrame(
        {
            "peer_ratio_7": [0.9, 0.9],
            "stock_unchanged_days": [10, 10],
            "zero_streak": [10, 10],
            "reason_codes": ["ZERO_STREAK,PEERS_SELLING,STOCK_FROZEN", "ZERO_STREAK"],
            "caveats": [None, None],
            "reasons": ["x", "y"],
            "possible_cause_code": [None, None],
            "possible_cause_label": [None, None],
        }
    )
    tagged = tag_alert_lanes(alerts)
    assert tagged.loc[0, "lane"] == "quarantine"
    assert "FROZEN_PEERS_LONG_STREAK" in str(tagged.loc[0, "quarantine_reason"])
    # Missing PEERS_SELLING+STOCK_FROZEN in codes → not this rule (may still be actionable)
    assert tagged.loc[1, "lane"] == "actionable" or "FROZEN_PEERS" not in str(tagged.loc[1, "quarantine_reason"] or "")
