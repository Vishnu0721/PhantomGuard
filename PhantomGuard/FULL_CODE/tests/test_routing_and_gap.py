"""Shelf-list routing, confirmed count gaps, and the cross-store ablation."""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from src.audit_service import confirmed_gap_rupees
from src.config import load_config
from src.evaluation import cross_store_ablation
from src.ranking import CHAIN_PEER_MAX, STORE_SILENT_SHARE, chain_supply_table, rank_top_k

ROOT = Path(__file__).resolve().parents[1]


def _row(**kw):
    base = {
        "date": pd.Timestamp("2025-01-01"), "store_id": "S1", "sku_id": "A", "candidate": True,
        "score_x": 5.0, "risk_x": 50.0, "est_value_missed": 1.0,
        "peer_ratio_7": 1.0, "store_zero_share": 0.1,
    }
    base.update(kw)
    return base


def test_chain_quiet_sku_leaves_every_store_list_and_is_listed_once():
    d = pd.Timestamp("2025-01-01")
    df = pd.DataFrame([
        _row(store_id="S1", sku_id="A", score_x=9, peer_ratio_7=0.2, product_name="Quiet", category="Grocery"),
        _row(store_id="S2", sku_id="A", score_x=8, peer_ratio_7=0.2, product_name="Quiet", category="Grocery"),
        _row(store_id="S1", sku_id="B", score_x=7, peer_ratio_7=1.1),
        _row(store_id="S2", sku_id="B", score_x=6, peer_ratio_7=1.1),
    ])
    df["date"] = d
    ranked = rank_top_k(df, "x", k=20)
    assert set(zip(ranked["store_id"], ranked["sku_id"])) == {("S1", "B"), ("S2", "B")}
    supply = chain_supply_table(df, "x")
    assert supply["sku_id"].tolist() == ["A"]
    assert int(supply["n_stores"].iloc[0]) == 2
    assert supply["peer_ratio_7"].iloc[0] < CHAIN_PEER_MAX


def test_silent_store_is_left_off_the_list():
    df = pd.DataFrame([
        _row(sku_id="A", store_zero_share=0.7),
        _row(sku_id="B", store_zero_share=0.9),
        _row(store_id="S2", sku_id="C", store_zero_share=0.2, score_x=4),
    ])
    ranked = rank_top_k(df, "x", k=20)
    assert ranked["store_id"].tolist() == ["S2"]
    assert chain_supply_table(df, "x").empty


def test_missing_peer_columns_do_not_change_ranking():
    df = pd.DataFrame({
        "date": pd.to_datetime(["2025-01-01"] * 3), "store_id": ["S1"] * 3,
        "sku_id": ["B", "A", "C"], "candidate": True,
        "score_x": [5.0, 5.0, 5.0], "risk_x": [50, 50, 50],
        "est_value_missed": [10.0, 10.0, 20.0],
    })
    assert rank_top_k(df, "x", k=3)["sku_id"].tolist() == ["C", "A", "B"]


def test_silent_share_matches_the_closure_config():
    for name in ("synthetic.yaml", "synthetic_medium.yaml", "synthetic_full.yaml", "real_template.yaml"):
        cfg = load_config(ROOT / "configs" / name)
        assert cfg["closure"]["zero_share_threshold"] == STORE_SILENT_SHARE


def test_confirmed_gap_uses_corrected_count_then_shelf_count_and_never_invents_one():
    assert confirmed_gap_rupees(10, 5, units_found=4) == 30
    assert confirmed_gap_rupees(10, 5, units_found=4, corrected_on_hand=7) == 15
    assert confirmed_gap_rupees(10, 5, units_found=12) == 0
    assert confirmed_gap_rupees(10, 5) is None
    assert confirmed_gap_rupees(10, 5, units_found=None, corrected_on_hand=np.nan) is None


def test_ablation_publishes_both_precisions_without_training():
    d = pd.Timestamp("2025-01-01")
    feats = pd.DataFrame({
        "date": [d] * 4, "store_id": ["S1", "S1", "S2", "S2"], "sku_id": ["A", "B", "A", "B"],
        "split": ["test"] * 4, "candidate": [True] * 4,
        "surprise": [5.0, 5.0, 5.0, 1.0], "peer_ratio_7": [0.1, 1.2, 0.1, 1.2],
        "trend_ratio": [1.0] * 4, "store_zero_share": [0.1] * 4, "est_value_missed": [1.0, 10.0, 1.0, 1.0],
        "on_hand": [5] * 4,
    })
    truth = pd.DataFrame({"date": [d, d], "store_id": ["S1", "S2"], "sku_id": ["B", "B"]})
    out = cross_store_ablation(feats, truth, k=1)
    assert out["available"] is True
    assert out["detector"] == "statistical"
    assert 0.0 <= out["with_cross_store_precision_at_k"] <= 1.0
    assert 0.0 <= out["without_cross_store_precision_at_k"] <= 1.0
    assert "finding" in out
    # The quiet item is off the list only on the "with" side, so S2's single slot is the local item.
    assert out["with_cross_store_precision_at_k"] == pytest.approx(1.0)
    assert out["without_cross_store_precision_at_k"] < out["with_cross_store_precision_at_k"]
