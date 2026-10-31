"""Phase A — gated stratified Top-K."""

from __future__ import annotations

import pandas as pd

from src.list_strata import apply_list_strata, early_candidate_mask
from src.ranking import rank_top_k

STRATA = {
    "enabled": True,
    "safe_slots": 3,
    "early_slots": 2,
    "early": {
        "min_streak": 1,
        "max_streak": 3,
        "min_surprise": 1.5,
        "min_base_rate": 0.5,
        "velocity_bands": ["fast", "medium"],
        "require_preferred_shelf": True,
        "prefer_promo": True,
        # Unit fixture: early scores are intentionally below safe; disable floor here.
        "min_score_ratio_vs_safe_tail": 0.0,
    },
}


def _frame():
    # 6 candidates same store-day: 3 late high-score safe, 2 gated early, 1 weak early (should not enter early pool)
    rows = []
    for _i, (sku, streak, sur, base, band, score) in enumerate(
        [
            ("SAFE1", 10, 5.0, 2.0, "fast", 90),
            ("SAFE2", 8, 4.0, 1.5, "medium", 80),
            ("SAFE3", 12, 6.0, 2.0, "slow", 70),
            ("EARLY1", 2, 2.5, 1.2, "fast", 40),
            ("EARLY2", 1, 2.0, 1.0, "medium", 35),
            ("WEAK", 1, 0.5, 0.2, "fast", 30),  # fails surprise/base gate
        ]
    ):
        rows.append(
            {
                "date": pd.Timestamp("2025-01-01"),
                "store_id": "S1",
                "sku_id": sku,
                "candidate": True,
                "score_x": float(score),
                "risk_x": float(score),
                "zero_streak": streak,
                "surprise": sur,
                "base_rate": base,
                "velocity_band": band,
                "peer_ratio_7": 1.0,
                "store_zero_share": 0.1,
                "promo_days_in_streak": 1 if sku.startswith("EARLY") else 0,
                "est_value_missed": 10.0,
            }
        )
    return pd.DataFrame(rows)


def test_early_mask_gates_weak_rows():
    df = _frame()
    m = early_candidate_mask(df, STRATA)
    by = {sku: bool(m[i]) for i, sku in enumerate(df["sku_id"])}
    assert by["EARLY1"] and by["EARLY2"]
    assert not by["WEAK"]
    assert not by["SAFE1"]  # streak too long


def test_strata_reserves_early_slots():
    df = _frame()
    out = rank_top_k(df, "x", k=5, fill_short_lists=False, list_strata_cfg=STRATA)
    assert len(out) == 5
    tiers = out["list_tier"].tolist()
    assert "strata_safe" in tiers
    assert "strata_early" in tiers
    early_skus = set(out.loc[out["list_tier"] == "strata_early", "sku_id"])
    assert early_skus <= {"EARLY1", "EARLY2"}
    assert "WEAK" not in set(out["sku_id"]) or out.loc[out["sku_id"] == "WEAK", "list_tier"].iloc[0] != "strata_early"
    assert out["rank"].tolist() == [1, 2, 3, 4, 5]


def test_strata_disabled_matches_legacy_path():
    df = _frame()
    legacy = rank_top_k(df, "x", k=3, fill_short_lists=False, list_strata_cfg={"enabled": False})
    assert set(legacy["list_tier"].unique()) == {"preferred"}
    assert apply_list_strata(df.rename(columns={"score_x": "score"}), k=3, strata_cfg={"enabled": False}) is None
