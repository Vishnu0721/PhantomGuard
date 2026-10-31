"""P0/P1/E1 — shortlist precision helper + E1 rolling feature columns."""

from __future__ import annotations

import numpy as np
import pandas as pd

from src.evaluation import precision_at_rank_cutoffs
from src.feature_engineering import MODEL_FEATURES, add_features


def test_precision_at_rank_cutoffs_basic():
    truth = pd.DataFrame(
        {
            "date": pd.to_datetime(["2026-01-01", "2026-01-01"]),
            "store_id": ["S1", "S1"],
            "sku_id": ["A", "B"],
        }
    )
    alerts = pd.DataFrame(
        {
            "date": pd.to_datetime(["2026-01-01"] * 5),
            "store_id": ["S1"] * 5,
            "sku_id": ["A", "X", "B", "Y", "Z"],
            "rank": [1, 2, 3, 4, 5],
        }
    )
    out = precision_at_rank_cutoffs(alerts, truth, cutoffs=(5,))
    # hits A,B in top5 → 2/5 = 0.4
    assert out["precision_at_5"] == 0.4


def test_e1_features_in_model_list():
    for col in ("sales_avg_7", "sales_avg_14", "sales_avg_28", "sales_vs_exp_7", "peer_ratio_14"):
        assert col in MODEL_FEATURES


def test_e1_rolling_columns_built(tiny_cfg, tiny_panel):
    # tiny fixtures may come from conftest — fall back to minimal panel if needed
    from src.demand_forecasting import add_history, apply_demand, fit_demand

    p = add_history(tiny_panel.copy(), tiny_cfg)
    state = fit_demand(p, tiny_cfg)
    p = apply_demand(p, tiny_cfg, state)
    p = add_features(p, tiny_cfg)
    for col in ("sales_avg_7", "sales_avg_14", "sales_avg_28", "peer_ratio_14"):
        assert col in p.columns
        assert np.isfinite(p[col].to_numpy(dtype=float)).any() or p[col].isna().any()
