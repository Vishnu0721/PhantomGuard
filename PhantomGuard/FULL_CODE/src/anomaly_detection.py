"""Detectors. Each returns a raw score and a 0-100 risk score for candidate rows (NaN elsewhere).

* rule        - consecutive zero-sale days while recorded stock is positive (the challenge baseline);
* statistical - Negative Binomial "surprise" of the zero run (-log10 probability) against frozen
                expected demand, damped when the same SKU is also failing to sell at peer stores or was
                already declining (chain-wide issue, delisting);
* supervised  - gradient-boosted classifier (default) or optional ranker trained on injected phantoms;
* hybrid      - weighted blend of statistical and supervised risk (weight from train / config).

Risk scores are ranking scores, NOT calibrated probabilities.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from .feature_engineering import MODEL_FEATURES

DETECTORS = ["rule", "statistical", "supervised", "hybrid"]
DEFAULT_HYBRID_SUPERVISED_WEIGHT = 0.5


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


def model_feature_names(model) -> list[str]:
    """Prefer names stored on the fitted model so older shipped pickles stay usable after feature adds."""
    names = getattr(model, "feature_name_", None)
    if names:
        return list(names)
    booster = getattr(model, "booster_", None)
    if booster is not None:
        try:
            return list(booster.feature_name())
        except Exception:  # pragma: no cover
            pass
    return list(MODEL_FEATURES)


def feature_matrix(model, X: pd.DataFrame) -> pd.DataFrame:
    feats = model_feature_names(model)
    missing = [c for c in feats if c not in X.columns]
    if missing:
        raise KeyError(f"scored panel missing model features: {missing}")
    return X[feats].astype(float)


def is_ranker(model) -> bool:
    """True for LightGBM rankers (predict only; no calibrated predict_proba)."""
    if model is None:
        return False
    if getattr(model, "_phantomguard_kind", "") == "lightgbm_ranker":
        return True
    return "ranker" in type(model).__name__.lower()


def is_pre70_model(model) -> bool:
    """Pre-70 pack booster — must not be scored via PhantomGuard MODEL_FEATURES."""
    if model is None:
        return False
    if getattr(model, "_phantomguard_kind", "") == "pre70_booster":
        return True
    return type(model).__name__ == "Pre70BoosterModel"


def predict_score_01(model, X: pd.DataFrame) -> np.ndarray:
    """Map model output to a [0, 1] ranking scale (not a calibrated probability)."""
    if model is None:
        return np.full(len(X), np.nan)
    if is_pre70_model(model):
        raise TypeError(
            "Pre70BoosterModel cannot score a PhantomGuard panel via predict_score_01; "
            "use src.pre70_adapter.apply_pre70_supervised_to_panel with a pack score lookup."
        )
    mat = feature_matrix(model, X)
    if is_ranker(model):
        raw = np.asarray(model.predict(mat), dtype=float)
        # Ranker margins → (0,1) via logistic; risk = 100 * this for hybrid averaging.
        return 1.0 / (1.0 + np.exp(-np.clip(raw, -20.0, 20.0)))
    return model.predict_proba(mat)[:, 1]


def supervised_score(p: pd.DataFrame, model) -> tuple[np.ndarray, np.ndarray]:
    prob = predict_score_01(model, p[model_feature_names(model)] if model is not None else p)
    return prob, 100.0 * prob


def predict_proba(model, X: pd.DataFrame) -> np.ndarray:
    """Back-compat name: [0,1] supervised score (classifier proba or mapped ranker score)."""
    return predict_score_01(model, X)


def clip_hybrid_weight(w: float | None) -> float:
    if w is None or (isinstance(w, float) and not np.isfinite(w)):
        return DEFAULT_HYBRID_SUPERVISED_WEIGHT
    return float(np.clip(float(w), 0.05, 0.95))


def blend_hybrid(stat_risk: np.ndarray, sup_risk: np.ndarray, supervised_weight: float | None) -> np.ndarray:
    w = clip_hybrid_weight(supervised_weight)
    return (1.0 - w) * stat_risk + w * sup_risk


def resolve_hybrid_weight(
    cfg: dict | None = None, model_info: dict | None = None, ship_meta: dict | None = None
) -> float:
    """Config override > train-selected > ship meta > 0.5. Never selected from public-dev here."""
    if cfg:
        ranking = cfg.get("ranking") or {}
        if ranking.get("hybrid_supervised_weight") is not None:
            return clip_hybrid_weight(ranking.get("hybrid_supervised_weight"))
    for blob in (model_info, ship_meta):
        if blob and blob.get("hybrid_supervised_weight") is not None:
            return clip_hybrid_weight(blob.get("hybrid_supervised_weight"))
        # nested under supervised info from pipeline metadata
        if blob and isinstance(blob.get("supervised"), dict):
            inner = blob["supervised"]
            if inner.get("hybrid_supervised_weight") is not None:
                return clip_hybrid_weight(inner.get("hybrid_supervised_weight"))
    return DEFAULT_HYBRID_SUPERVISED_WEIGHT


def apply_hybrid_weight(p: pd.DataFrame, supervised_weight: float | None) -> pd.DataFrame:
    """Recompute hybrid columns from statistical + supervised risks (no model reload)."""
    need = ("risk_statistical", "risk_supervised", "candidate")
    if any(c not in p.columns for c in need):
        return p
    w = clip_hybrid_weight(supervised_weight)
    out = p.copy()
    cand = out["candidate"].to_numpy()
    stat = out["risk_statistical"].to_numpy(dtype=float)
    sup = out["risk_supervised"].to_numpy(dtype=float)
    hybrid = blend_hybrid(stat, sup, w)
    out["risk_hybrid"] = np.where(cand, np.round(hybrid, 1), np.nan)
    out["score_hybrid"] = out["risk_hybrid"]
    return out


def score_all(p: pd.DataFrame, model=None, hybrid_supervised_weight: float | None = None) -> pd.DataFrame:
    """Adds score_<detector> and risk_<detector> columns (NaN for non-candidates).

    Pre-70 pack boosters are skipped here (wrong feature schema). Pipeline must join
    pack scores via ``apply_pre70_supervised_to_panel`` after calling score_all(model=None)
    or score_all with a normal supervised model.
    """
    cand = p["candidate"].to_numpy()
    out = {}
    out["rule"] = rule_score(p)
    out["statistical"] = statistical_score(p)
    if model is not None and not is_pre70_model(model):
        out["supervised"] = (np.full(len(p), np.nan), np.full(len(p), np.nan))
        idx = np.flatnonzero(cand)
        if len(idx):
            prob = predict_score_01(model, p.iloc[idx])
            out["supervised"][0][idx] = prob
            out["supervised"][1][idx] = 100.0 * prob
        hybrid = blend_hybrid(out["statistical"][1], out["supervised"][1], hybrid_supervised_weight)
        out["hybrid"] = (hybrid, hybrid)
    for name, (score, risk) in out.items():
        p[f"score_{name}"] = np.where(cand, score, np.nan)
        p[f"risk_{name}"] = np.where(cand, np.round(risk, 1), np.nan)
    return p


def available_detectors(p: pd.DataFrame) -> list[str]:
    return [d for d in DETECTORS if f"score_{d}" in p.columns]
