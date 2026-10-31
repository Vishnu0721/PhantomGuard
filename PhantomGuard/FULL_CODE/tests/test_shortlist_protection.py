"""Phase 1/2/7 — E0 freeze helpers, FP analysis, protected Top-8 merge."""

from __future__ import annotations

import pandas as pd

from src.e0_freeze import compare_shortlist_membership, dump_shortlist
from src.error_analysis import build_fp_analysis, false_positives_ranks
from src.protected_shortlist import (
    assert_head_unchanged,
    maybe_apply_protected_shortlist,
    merge_protected_shortlist,
)


def test_dump_and_membership_identity():
    alerts = pd.DataFrame(
        {
            "date": pd.to_datetime(["2026-06-10"] * 4),
            "store_id": ["S1"] * 4,
            "sku_id": ["A", "B", "C", "D"],
            "rank": [1, 2, 3, 4],
        }
    )
    top = dump_shortlist(alerts, max_rank=3)
    assert list(top["sku_id"]) == ["A", "B", "C"]
    cmp = compare_shortlist_membership(top, top, max_rank=3)
    assert cmp["unchanged_order"] is True
    assert cmp["share_same_set"] == 1.0


def test_protected_merge_keeps_head():
    base = pd.DataFrame(
        {
            "date": pd.to_datetime(["2026-06-10"] * 8),
            "store_id": ["S1"] * 8,
            "sku_id": [f"H{i}" for i in range(1, 9)],
            "rank": list(range(1, 9)),
        }
    )
    new = pd.DataFrame(
        {
            "date": pd.to_datetime(["2026-06-10"] * 20),
            "store_id": ["S1"] * 20,
            "sku_id": [f"N{i}" for i in range(1, 21)],
            "rank": list(range(1, 21)),
        }
    )
    merged = merge_protected_shortlist(base, new, k=20, protect_k=8)
    assert list(merged.loc[merged["rank"] <= 8, "sku_id"]) == [f"H{i}" for i in range(1, 9)]
    assert len(merged) == 20
    gate = assert_head_unchanged(base, merged, protect_k=8)
    assert gate["pass"] is True


def test_maybe_apply_disabled_is_noop():
    alerts = pd.DataFrame(
        {
            "date": pd.to_datetime(["2026-06-10"]),
            "store_id": ["S1"],
            "sku_id": ["A"],
            "rank": [1],
        }
    )
    out, gate = maybe_apply_protected_shortlist(alerts, {"ranking": {"protected_shortlist": {"enabled": False}}})
    assert gate is None
    assert out is alerts


def test_fp_tail_flags_non_hits():
    truth = pd.DataFrame(
        {
            "date": pd.to_datetime(["2026-06-10"]),
            "store_id": ["S1"],
            "sku_id": ["HIT"],
            "label_type": ["phantom"],
        }
    )
    alerts = pd.DataFrame(
        {
            "date": pd.to_datetime(["2026-06-10"] * 3),
            "store_id": ["S1"] * 3,
            "sku_id": ["HIT", "FP1", "FP2"],
            "rank": [1, 9, 12],
            "reasons": ["GOOD", "PEERS_ALSO_LOW:x", "ZERO_STREAK:y"],
        }
    )
    fp = false_positives_ranks(alerts, truth, rank_lo=9, rank_hi=20)
    assert set(fp["sku_id"]) == {"FP1", "FP2"}
    detail, summary = build_fp_analysis(alerts, truth, start="2026-06-01", end="2026-06-30")
    assert summary["n_false_positives_rank_9_20"] == 2
