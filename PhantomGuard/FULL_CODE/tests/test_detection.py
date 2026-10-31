from __future__ import annotations

import ast
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from src.anomaly_detection import score_all
from src.feature_engineering import build_features
from src.injection import inject_episodes
from src.ranking import rank_top_k

ROOT = Path(__file__).resolve().parents[1]


def test_candidates_require_positive_stock_and_observed_sales(tiny_features):
    feats, _ = tiny_features
    c = feats[feats["candidate"]]
    assert (c["on_hand"] >= 1).all()
    assert c["sales_observed"].all()
    assert (c["units_sold"] == 0).all()
    assert (c["zero_streak"] >= 1).all()
    assert not c["closure_flag"].any()


@pytest.mark.parametrize("det", ["rule", "statistical"])
def test_ranking_top_k_and_eligibility(tiny_features, det):
    feats, _ = tiny_features
    a = rank_top_k(feats, det, k=20)
    per = a.groupby(["date", "store_id"]).size()
    assert per.max() <= 20
    assert (a["on_hand"] >= 1).all()
    assert a.groupby(["date", "store_id"])["rank"].apply(lambda r: list(r) == list(range(1, len(r) + 1))).all()


def test_ranking_is_deterministic_with_tie_break():
    df = pd.DataFrame(
        {
            "date": pd.to_datetime(["2025-01-01"] * 5),
            "store_id": ["S1"] * 5,
            "sku_id": ["B", "A", "C", "D", "E"],
            "candidate": True,
            "score_x": [5.0, 5.0, 5.0, 1.0, np.nan],
            "risk_x": [50, 50, 50, 10, np.nan],
            "est_value_missed": [10.0, 10.0, 20.0, 99.0, 1.0],
        }
    )
    a = rank_top_k(df, "x", k=3)
    assert a["sku_id"].tolist() == ["C", "A", "B"]  # value desc, then sku asc
    b = rank_top_k(df.sample(frac=1, random_state=1), "x", k=3)
    assert b["sku_id"].tolist() == a["sku_id"].tolist()
    assert "E" not in rank_top_k(df, "x", k=10)["sku_id"].tolist()  # NaN score never ranked


def test_frozen_baseline_keeps_expected_demand_during_injected_streak(tiny_cfg, tiny_panel, tiny_features):
    _, state = tiny_features
    p_inj, ep = inject_episodes(tiny_panel, tiny_cfg, {"t": ("2025-03-01", "2025-08-31")}, seed=1)
    feats, _ = build_features(p_inj, tiny_cfg, state)
    e = ep.iloc[0]
    rows = feats[
        (feats["store_id"].astype(str) == e["store_id"])
        & (feats["sku_id"].astype(str) == e["sku_id"])
        & (feats["date"] >= e["start_date"])
        & (feats["date"] <= e["end_date"])
    ]
    rows = rows[rows["zero_streak"] > 0]
    # base rate frozen at streak start: constant across the streak, so surprise keeps growing
    assert rows["base_rate"].nunique() == 1
    assert rows["surprise"].is_monotonic_increasing


def test_injection_keeps_missing_sales_missing(tiny_cfg, tiny_panel):
    p_inj, _ = inject_episodes(tiny_panel, tiny_cfg, {"t": ("2025-03-01", "2025-08-31")}, seed=2)
    before = tiny_panel["units_sold"].isna()
    assert (p_inj["units_sold"].isna() == before).all()
    assert (p_inj.loc[p_inj["inj_label"] == 1, "units_sold"].fillna(0) == 0).all()


def test_scores_are_bounded(tiny_features):
    feats, _ = tiny_features
    for det in ("rule", "statistical"):
        r = feats[f"risk_{det}"].dropna()
        assert r.between(0, 100).all()
        assert feats.loc[~feats["candidate"], f"score_{det}"].isna().all()


@pytest.mark.parametrize(
    "surprise,text",
    [
        (np.log10(268_431), "about 1 in 270,000"),
        (np.log10(200), "about 1 in 200"),
        (-np.log10(0.25), "about 25%"),
        (-np.log10(0.034), "about 3.4%"),
        (12.0, "less than 1 in 1 billion"),
    ],
)
def test_chance_text_gives_plain_odds(surprise, text):
    from src.explain import chance_text

    assert chance_text(surprise) == text


def test_features_do_not_depend_on_hidden_labels(tiny_cfg, tiny_panel, tiny_features, tmp_path):
    """Recompute features with the hidden label file pointed elsewhere: results must be identical."""
    import copy

    feats, state = tiny_features
    cfg = copy.deepcopy(tiny_cfg)
    cfg["dataset"]["labels"]["hidden_eval_path"] = str(tmp_path / "nope.csv")
    feats2, _ = build_features(tiny_panel, cfg, state)
    score_all(feats2)
    pd.testing.assert_series_equal(feats["score_statistical"], feats2["score_statistical"])


def test_only_evaluation_module_reads_hidden_labels():
    offenders = []
    for f in (ROOT / "src").glob("*.py"):
        if f.name in ("evaluation.py", "config.py", "data_loader.py", "pipeline.py"):
            continue
        if "hidden_eval_path" in f.read_text(encoding="utf-8"):
            offenders.append(f.name)
    assert not offenders
    # data_loader may only mention it to refuse loading it as training labels
    tree = ast.parse((ROOT / "src" / "data_loader.py").read_text(encoding="utf-8"))
    names = [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and n.value == "hidden_eval_path"]
    assert len(names) == 1
    # the pipeline calls the evaluation loader only after predictions are exported
    src = (ROOT / "src" / "pipeline.py").read_text(encoding="utf-8")
    assert src.index("export_predictions(test_alerts") < src.index("load_hidden_labels(cfg)")
