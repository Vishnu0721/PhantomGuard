"""Phase 2 — second-stage fill ranker on existing pre70 scores + relative features.

Does NOT retrain / replace the pre70 booster (that would collapse ~79% → ~44%).
Trains a small LightGBM on injection labels using score + relative features, then
re-ranks protect8 fill slots. Selection = injection store-day P@K only.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from .protect8_fill import PROTECT_K, TOP_K, protect_head_fill
from .relative_features import RELATIVE_FEATURE_NAMES, add_relative_features
from .train_model import injection_store_day_precision_at_k

STAGE2_BASE = [
    "risk_score",
    "surprise",
    "zero_streak",
    "base_rate",
    "expected_units_in_streak",
    "peer_ratio_7",
    "stock_unchanged_days",
    "store_zero_share",
]


def _feature_matrix(df: pd.DataFrame, cols: list[str]) -> np.ndarray:
    mats = []
    for c in cols:
        if c in df.columns:
            v = pd.to_numeric(df[c], errors="coerce").to_numpy(dtype=float)
        else:
            v = np.zeros(len(df), dtype=float)
        v = np.where(np.isfinite(v), v, 0.0)
        mats.append(v)
    return np.column_stack(mats) if mats else np.zeros((len(df), 0))


def prepare_stage2_frame(candidates: pd.DataFrame) -> tuple[pd.DataFrame, list[str]]:
    out = add_relative_features(candidates)
    cols = [c for c in STAGE2_BASE + RELATIVE_FEATURE_NAMES if c in out.columns or c in RELATIVE_FEATURE_NAMES]
    # ensure relative cols exist
    for c in RELATIVE_FEATURE_NAMES:
        if c not in out.columns:
            out[c] = np.nan
    cols = [c for c in STAGE2_BASE + RELATIVE_FEATURE_NAMES]
    return out, cols


def train_stage2_ranker(
    train_df: pd.DataFrame,
    val_df: pd.DataFrame,
    feat_cols: list[str],
    *,
    seed: int = 42,
    top_k: int = TOP_K,
) -> tuple[Any, dict[str, Any]]:
    if "inj_label" not in train_df.columns or "inj_label" not in val_df.columns:
        raise ValueError("inj_label required")
    Xtr = _feature_matrix(train_df, feat_cols)
    ytr = train_df["inj_label"].to_numpy(dtype=int)
    Xva = _feature_matrix(val_df, feat_cols)
    yva = val_df["inj_label"].to_numpy(dtype=int)
    if ytr.sum() < 20:
        raise RuntimeError(f"too few train injection positives: {int(ytr.sum())}")

    import lightgbm as lgb

    model = lgb.LGBMClassifier(
        n_estimators=120,
        max_depth=5,
        learning_rate=0.05,
        subsample=0.9,
        colsample_bytree=0.9,
        random_state=seed,
        verbose=-1,
    )
    model.fit(
        Xtr,
        ytr,
        eval_set=[(Xva, yva)],
        callbacks=[lgb.early_stopping(25, verbose=False)],
    )
    model._phantomguard_kind = "stage2_fill_ranker"

    # Injection selection: score val candidates and measure store-day P@K among inj-positive days
    val_scored = val_df.copy()
    proba = model.predict_proba(Xva)[:, 1]
    val_scored["stage2_score"] = proba
    inj_p = injection_store_day_precision_at_k(
        val_scored,
        val_scored["stage2_score"].to_numpy(),
        yva,
        k=top_k,
    )
    base_p = injection_store_day_precision_at_k(
        val_scored,
        pd.to_numeric(val_scored["risk_score"], errors="coerce").fillna(0).to_numpy(),
        yva,
        k=top_k,
    )
    meta = {
        "val_injection_p_at_k_stage2": round(float(inj_p), 6),
        "val_injection_p_at_k_risk": round(float(base_p), 6),
        "keep_vs_risk_on_injection": bool(inj_p >= base_p - 1e-6),
        "n_train": int(len(train_df)),
        "n_val": int(len(val_df)),
        "n_train_pos": int(ytr.sum()),
        "n_val_pos": int(yva.sum()),
        "feat_cols": feat_cols,
    }
    return model, meta


def apply_stage2_scores(model: Any, candidates: pd.DataFrame, feat_cols: list[str]) -> pd.DataFrame:
    out, _ = prepare_stage2_frame(candidates)
    X = _feature_matrix(out, feat_cols)
    out = out.copy()
    out["stage2_score"] = model.predict_proba(X)[:, 1]
    # Fill ranking uses stage2 as risk_score; keep original under risk_supervised
    if "risk_score" in out.columns:
        out["risk_supervised"] = out["risk_score"]
    out["risk_score"] = out["stage2_score"] * 100.0  # export confidence scale-ish
    return out


def build_stage2_protect8_list(
    alerts: pd.DataFrame,
    candidates: pd.DataFrame,
    model: Any,
    feat_cols: list[str],
    *,
    protect_k: int = PROTECT_K,
    top_k: int = TOP_K,
) -> pd.DataFrame:
    scored = apply_stage2_scores(model, candidates, feat_cols)
    return protect_head_fill(
        alerts,
        scored,
        protect_k=protect_k,
        top_k=top_k,
        list_source_tail="stage2_fill",
    )


def save_stage2_bundle(path: Path, model: Any, feat_cols: list[str], meta: dict) -> None:
    path.mkdir(parents=True, exist_ok=True)
    (path / "feat_cols.json").write_text(json.dumps(feat_cols, indent=2) + "\n", encoding="utf-8")
    (path / "meta.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    model.booster_.save_model(str(path / "stage2_model.txt"))


def load_stage2_bundle(path: Path) -> tuple[Any, list[str], dict]:
    import lightgbm as lgb

    feat_cols = json.loads((path / "feat_cols.json").read_text(encoding="utf-8"))
    meta = json.loads((path / "meta.json").read_text(encoding="utf-8"))
    booster = lgb.Booster(model_file=str(path / "stage2_model.txt"))
    # thin wrapper for predict_proba
    class _Wrap:
        def predict_proba(self, X):
            p = booster.predict(X)
            p = np.asarray(p, dtype=float)
            return np.column_stack([1.0 - p, p])

    return _Wrap(), feat_cols, meta
