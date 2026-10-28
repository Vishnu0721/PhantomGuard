"""Detectors. Each returns a raw score and a 0-100 risk score for candidate rows (NaN elsewhere).

* rule        - consecutive zero-sale days while recorded stock is positive (the challenge baseline);
* statistical - Negative Binomial "surprise" of the zero run (-log10 probability) against frozen
                expected demand, damped when the same SKU is also failing to sell at peer stores or was
                already declining (chain-wide issue, delisting);
* supervised  - gradient-boosted classifier trained on injected phantom episodes;
* hybrid      - average of statistical and supervised risk.

Risk scores are ranking scores, NOT calibrated probabilities.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .feature_engineering import MODEL_FEATURES

DETECTORS = ["rule", "statistical", "supervised", "hybrid"]


def rule_score(p: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
    s = p["zero_streak"].to_numpy(dtype=float)
    return s, 100.0 * (1.0 - np.exp(-s / 7.0))


def statistical_score(p: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
    surprise = p["surprise"].to_numpy(dtype=float)
    peer = p["peer_ratio_7"].to_numpy(dtype=float)
    peer_factor = np.where(np.isnan(peer), 1.0, np.clip(peer / 0.7, 0.3, 1.0))
    trend_factor = np.clip(p["trend_ratio"].to_numpy(dtype=float) / 0.7, 0.4, 1.0)
    s = surprise * peer_factor * trend_factor
    return s, 100.0 * (1.0 - np.exp(-s / 3.0))


def supervised_score(p: pd.DataFrame, model) -> tuple[np.ndarray, np.ndarray]:
    prob = predict_proba(model, p[MODEL_FEATURES])
    return prob, 100.0 * prob


def predict_proba(model, X: pd.DataFrame) -> np.ndarray:
    if model is None:
        return np.full(len(X), np.nan)
    return model.predict_proba(X.astype(float))[:, 1]


def score_all(p: pd.DataFrame, model=None) -> pd.DataFrame:
    """Adds score_<detector> and risk_<detector> columns (NaN for non-candidates)."""
    cand = p["candidate"].to_numpy()
    out = {}
    out["rule"] = rule_score(p)
    out["statistical"] = statistical_score(p)
    if model is not None:
        out["supervised"] = (np.full(len(p), np.nan), np.full(len(p), np.nan))
        idx = np.flatnonzero(cand)
        if len(idx):
            prob = predict_proba(model, p.iloc[idx][MODEL_FEATURES])
            out["supervised"][0][idx] = prob
            out["supervised"][1][idx] = 100.0 * prob
        hybrid = 0.5 * (out["statistical"][1] + out["supervised"][1])
        out["hybrid"] = (hybrid, hybrid)
    for name, (score, risk) in out.items():
        p[f"score_{name}"] = np.where(cand, score, np.nan)
        p[f"risk_{name}"] = np.where(cand, np.round(risk, 1), np.nan)
    return p


def available_detectors(p: pd.DataFrame) -> list[str]:
    return [d for d in DETECTORS if f"score_{d}" in p.columns]
