"""Supervised detector trained on injected phantom episodes (never on hidden evaluation labels).

Training rows: candidate rows in the training split of the injected panel. Validation rows (for early
stopping and development metrics): candidate rows in the validation split. Rows without an injected
episode are treated as negatives; some may be real, unlabelled phantoms (positive-unlabelled noise).
If legitimately supplied training labels exist (dataset.labels.training_labels_path) they are added
as extra positives.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .feature_engineering import MODEL_FEATURES
from .utils import get_logger

log = get_logger()


def _make_model(n_pos: int, n_neg: int):
    try:
        import lightgbm as lgb
        return lgb.LGBMClassifier(n_estimators=800, learning_rate=0.03, num_leaves=31, min_child_samples=80,
                                  subsample=0.8, subsample_freq=1, colsample_bytree=0.8, reg_lambda=1.0,
                                  verbose=-1, random_state=0), "lightgbm"
    except Exception:  # pragma: no cover
        from sklearn.ensemble import HistGradientBoostingClassifier
        return HistGradientBoostingClassifier(max_iter=400, learning_rate=0.05, random_state=0), "sklearn_hgb"


def train_supervised(p_inj: pd.DataFrame, cfg: dict, extra_labels: pd.DataFrame | None = None):
    y_all = p_inj["inj_label"].to_numpy().astype(int)
    if extra_labels is not None and len(extra_labels):
        key = pd.MultiIndex.from_frame(p_inj[["date", "store_id", "sku_id"]].astype({"store_id": str, "sku_id": str}))
        lab = pd.MultiIndex.from_frame(extra_labels[["date", "store_id", "sku_id"]])
        y_all = np.maximum(y_all, key.isin(lab).astype(int))
    cand = p_inj["candidate"].to_numpy()
    split = p_inj["split"].to_numpy()
    # Reliable negatives (positive-unlabelled learning): an un-injected row whose zero run is already very
    # unlikely under expected demand may be a real, unlabelled phantom, so it is not used as a negative.
    max_neg_surprise = float(cfg["training"].get("reliable_negative_max_surprise", 2.0))
    unreliable = (y_all == 0) & (p_inj["surprise"].to_numpy() >= max_neg_surprise)
    tr = cand & (split == "train") & ~unreliable
    va = cand & (split == "val") & ~unreliable
    X = p_inj[MODEL_FEATURES].astype(float)
    n_pos, n_neg = int(y_all[tr].sum()), int((1 - y_all[tr]).sum())
    if n_pos < 20:
        log.warning("Only %d positive training rows; supervised detector disabled", n_pos)
        return None, {"status": "disabled", "reason": f"only {n_pos} positive rows"}
    model, kind = _make_model(n_pos, n_neg)
    info = {"status": "trained", "kind": kind, "train_rows": int(tr.sum()), "train_positives": n_pos,
            "excluded_unreliable_negatives": int((unreliable & cand & (split != "test")).sum()),
            "val_rows": int(va.sum()), "val_positives": int(y_all[va].sum()), "features": MODEL_FEATURES,
            "label_source": "injected episodes" + (" + supplied training labels" if extra_labels is not None else "")}
    if kind == "lightgbm":
        import lightgbm as lgb
        import warnings
        warnings.filterwarnings("ignore", message=".*eval_set.*deprecated.*")
        model.fit(X[tr], y_all[tr], eval_set=[(X[va], y_all[va])], eval_metric="average_precision",
                  callbacks=[lgb.early_stopping(60, verbose=False)])
        info["best_iteration"] = int(model.best_iteration_ or model.n_estimators)
        imp = pd.Series(model.booster_.feature_importance("gain"), index=MODEL_FEATURES)
        info["feature_importance_gain"] = (imp / imp.sum()).sort_values(ascending=False).round(4).to_dict()
    else:
        model.fit(X[tr], y_all[tr])
    if va.any() and y_all[va].any():
        from sklearn.metrics import average_precision_score
        info["val_average_precision_injected"] = float(average_precision_score(y_all[va], model.predict_proba(X[va])[:, 1]))
    log.info("Supervised detector: %s", {k: v for k, v in info.items() if k not in ("features", "feature_importance_gain")})
    return model, info
