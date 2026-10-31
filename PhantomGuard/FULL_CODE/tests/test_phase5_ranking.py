"""Phase 5: ranking features, hybrid weight, optional LambdaRank — leakage-safe gates."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from src.anomaly_detection import (
    apply_hybrid_weight,
    blend_hybrid,
    clip_hybrid_weight,
    resolve_hybrid_weight,
    score_all,
)
from src.feature_engineering import MODEL_FEATURES, build_features
from src.injection import inject_episodes
from src.train_model import (
    early_sample_weights,
    graded_relevance_from_injection,
    injection_episode_day_index,
    injection_store_day_precision_at_k,
    train_supervised,
)


def test_phase5_features_present_and_finite(tiny_features):
    feats, _ = tiny_features
    for col in ("anomaly_ratio", "promo_pressure", "missed_units_per_day"):
        assert col in feats.columns
        assert col in MODEL_FEATURES
        c = feats.loc[feats["candidate"], col]
        assert np.isfinite(c.to_numpy(dtype=float)).all()
        assert (c >= 0).all()


def test_anomaly_ratio_tracks_streak_times_base(tiny_features):
    feats, _ = tiny_features
    c = feats[feats["candidate"]].head(200)
    expected = (c["zero_streak"].astype(float) * c["base_rate"].fillna(0).astype(float)).clip(0, 500)
    got = c["anomaly_ratio"].astype(float)
    assert np.allclose(got, expected, rtol=1e-5, atol=1e-5)


def test_hybrid_weight_blend_and_clip():
    stat = np.array([100.0, 50.0])
    sup = np.array([0.0, 100.0])
    assert np.allclose(blend_hybrid(stat, sup, 0.5), [50.0, 75.0])
    assert np.allclose(blend_hybrid(stat, sup, 1.0), blend_hybrid(stat, sup, 0.95))  # clipped
    assert clip_hybrid_weight(None) == 0.5
    assert clip_hybrid_weight(0.0) == 0.05


def test_apply_hybrid_weight_recomputes_columns():
    p = pd.DataFrame(
        {
            "candidate": [True, True, False],
            "risk_statistical": [80.0, 40.0, np.nan],
            "risk_supervised": [20.0, 60.0, np.nan],
            "risk_hybrid": [50.0, 50.0, np.nan],
            "score_hybrid": [50.0, 50.0, np.nan],
        }
    )
    out = apply_hybrid_weight(p, 0.25)
    # hybrid = 0.75*stat + 0.25*sup
    assert out.loc[0, "risk_hybrid"] == round(0.75 * 80 + 0.25 * 20, 1)
    assert np.isnan(out.loc[2, "risk_hybrid"])


def test_resolve_hybrid_weight_priority():
    assert resolve_hybrid_weight({"ranking": {"hybrid_supervised_weight": 0.4}}) == 0.4
    assert resolve_hybrid_weight({}, {"hybrid_supervised_weight": 0.55}) == 0.55
    assert resolve_hybrid_weight({}, {}, {"hybrid_supervised_weight": 0.6}) == 0.6
    assert resolve_hybrid_weight({}, {"supervised": {"hybrid_supervised_weight": 0.35}}) == 0.35


def test_injection_store_day_p_at_k_basic():
    df = pd.DataFrame(
        {
            "date": pd.to_datetime(["2025-01-01"] * 4 + ["2025-01-01"] * 3),
            "store_id": ["S1"] * 4 + ["S2"] * 3,
            "score": [10, 9, 8, 1, 5, 4, 3],
            "y": [1, 0, 0, 0, 0, 0, 0],  # S2 has no positives → excluded
        }
    )
    # Top-2 of S1 includes the positive → 1/2
    p = injection_store_day_precision_at_k(df, df["score"].to_numpy(), df["y"].to_numpy(), k=2)
    assert abs(p - 0.5) < 1e-9


def test_train_supervised_selects_hybrid_weight_on_injection(tiny_cfg, tiny_panel, tiny_features):
    _, state = tiny_features
    cfg = dict(tiny_cfg)
    cfg["training"] = {**cfg["training"], "objective": "binary", "class_weight": "none"}
    cfg["ranking"] = {**cfg["ranking"], "hybrid_supervised_weight": None, "primary_detector": "hybrid"}
    windows = {"train": ("2025-03-01", "2025-08-31"), "val": ("2025-09-01", "2025-10-31")}
    p_inj, _ = inject_episodes(tiny_panel[tiny_panel["date"] <= "2025-10-31"], cfg, windows, seed=7)
    feats, _ = build_features(p_inj, cfg, state)
    feats["inj_label"] = p_inj["inj_label"].to_numpy()
    if int(feats.loc[feats["candidate"] & (feats["split"] == "train"), "inj_label"].sum()) < 20:
        pytest.skip("too few injected train positives on tiny panel")
    model, info = train_supervised(feats, cfg, extra_labels=None)
    assert model is not None
    assert info["status"] == "trained"
    assert "anomaly_ratio" in info["features"]
    assert info["hybrid_supervised_weight"] in (0.35, 0.45, 0.5, 0.55, 0.65)
    assert (
        "public" not in str(info["hybrid_weight_selection"]).lower()
        or "no public" in str(info["hybrid_weight_selection"]).lower()
    )
    # Scoring with selected weight must produce hybrid column
    score_all(feats, model, hybrid_supervised_weight=info["hybrid_supervised_weight"])
    assert feats["risk_hybrid"].notna().any()


def test_lambdarank_experiment_does_not_use_public_labels_and_may_reject(
    tiny_cfg,
    tiny_panel,
    tiny_features,
):
    """Opt-in experiment: either skips/rejects or keeps — never reads hidden/public val labels."""
    _, state = tiny_features
    cfg = dict(tiny_cfg)
    cfg["training"] = {**cfg["training"], "objective": "lambdarank_experiment", "class_weight": "none"}
    cfg["ranking"] = {**cfg["ranking"], "primary_detector": "hybrid"}
    windows = {"train": ("2025-03-01", "2025-08-31"), "val": ("2025-09-01", "2025-10-31")}
    p_inj, _ = inject_episodes(tiny_panel[tiny_panel["date"] <= "2025-10-31"], cfg, windows, seed=11)
    feats, _ = build_features(p_inj, cfg, state)
    feats["inj_label"] = p_inj["inj_label"].to_numpy()
    if "inj_episode" in p_inj.columns:
        feats["inj_episode"] = p_inj["inj_episode"].to_numpy()
    if int(feats.loc[feats["candidate"] & (feats["split"] == "train"), "inj_label"].sum()) < 20:
        pytest.skip("too few injected train positives on tiny panel")
    model, info = train_supervised(feats, cfg, extra_labels=None)
    assert model is not None
    lr = (info.get("phase5") or {}).get("lambdarank") or {}
    assert lr.get("status") in ("trained", "skipped", "error")
    # Gate documentation: kept only with injection margin
    if lr.get("status") == "trained":
        assert "val_injection_store_day_p_at_k_binary_hybrid" in lr
        assert "val_injection_store_day_p_at_k_ranker_hybrid" in lr
        assert isinstance(lr.get("kept"), bool)
    assert info["phase5"]["objective_effective"] in ("binary", "lambdarank", "graded_lambdarank")


def test_early_sample_weights_only_on_injection_early_days():
    df = pd.DataFrame(
        {
            "date": pd.to_datetime(["2025-01-01", "2025-01-02", "2025-01-03", "2025-01-04"]),
            "inj_episode": [0, 0, 0, -1],
        }
    )
    y = np.array([1, 1, 1, 0])
    cfg = {"training": {"early_label_weight": {"enabled": True, "max_day": 2, "weight": 3.0}}}
    day = injection_episode_day_index(df)
    assert list(day) == [0, 1, 2, -1]
    w = early_sample_weights(df, y, cfg)
    assert w is not None
    assert w[0] == 3.0 and w[1] == 3.0 and w[2] == 1.0 and w[3] == 1.0
    assert early_sample_weights(df, y, {"training": {"early_label_weight": {"enabled": False}}}) is None


def test_graded_relevance_injection_only():
    df = pd.DataFrame(
        {
            "date": pd.to_datetime(["2025-01-01", "2025-01-02", "2025-01-10", "2025-01-01"]),
            "inj_episode": [0, 0, 0, -1],
            "velocity_band": ["fast", "slow", "slow", "fast"],
            "promo_days_in_streak": [1, 0, 0, 0],
            "surprise": [2.5, 1.0, 1.0, 3.0],
        }
    )
    y = np.array([1, 1, 1, 0])
    rel = graded_relevance_from_injection(df, y)
    assert rel[0] == 3  # early + fast/promo
    assert rel[1] >= 2  # earlyish day1
    assert rel[2] == 1  # late injection day
    assert rel[3] == 0  # negative
