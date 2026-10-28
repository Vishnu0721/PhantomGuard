"""Supervised detector trained on injected phantom episodes (never on hidden evaluation labels).

Training rows: candidate rows in the training split of the injected panel. Validation rows (for early
stopping and development metrics): candidate rows in the validation split, labelled by **injection
only**. Rows without an injected episode are treated as negatives; some may be real, unlabelled
phantoms (positive-unlabelled noise).

If legitimately supplied training labels exist (dataset.labels.training_labels_path) they are added
as extra positives **only on the train split**. They must not drive early stopping or class-weight
selection on the same calendar window used for published public-label scores (TalentAP public
dev_truth falls entirely in the val window, so it is ignored for fitting under this rule).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .anomaly_detection import statistical_score
from .feature_engineering import MODEL_FEATURES
from .utils import get_logger

log = get_logger()

# LightGBM: pin behaviour across machines (docs: set deterministic with force_col_wise / force_row_wise).
_LGBM_DETERMINISTIC = dict(
    deterministic=True,
    force_col_wise=True,
    random_state=0,
)


def _make_model(scale_pos_weight: float = 1.0):
    try:
        import lightgbm as lgb
        return lgb.LGBMClassifier(
            n_estimators=800, learning_rate=0.03, num_leaves=31, min_child_samples=80,
            subsample=0.8, subsample_freq=1, colsample_bytree=0.8, reg_lambda=1.0,
            scale_pos_weight=scale_pos_weight, verbose=-1, **_LGBM_DETERMINISTIC,
        ), "lightgbm"
    except Exception:  # pragma: no cover
        from sklearn.ensemble import HistGradientBoostingClassifier
        return HistGradientBoostingClassifier(max_iter=400, learning_rate=0.05, random_state=0), "sklearn_hgb"


def train_supervised(p_inj: pd.DataFrame, cfg: dict, extra_labels: pd.DataFrame | None = None):
    y_inj = p_inj["inj_label"].to_numpy().astype(int)
    y_all = y_inj.copy()
    labels_on_train = 0
    if extra_labels is not None and len(extra_labels):
        key = pd.MultiIndex.from_frame(p_inj[["date", "store_id", "sku_id"]].astype({"store_id": str, "sku_id": str}))
        lab = pd.MultiIndex.from_frame(extra_labels[["date", "store_id", "sku_id"]])
        match = np.asarray(key.isin(lab), dtype=bool)
        train_mask_rows = (p_inj["split"].to_numpy() == "train")
        # Leakage-safe: public / supplied labels may only augment the train split.
        before = int(y_all[train_mask_rows].sum())
        y_all = np.where(train_mask_rows, np.maximum(y_all, match.astype(int)), y_all)
        labels_on_train = int(y_all[train_mask_rows].sum()) - before
        # Val / test rows keep injection labels only (used for early stopping and class-weight choice).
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
    info = {
        "status": "trained", "train_rows": int(tr.sum()), "train_positives": n_pos,
        "excluded_unreliable_negatives": int((unreliable & cand & (split != "test")).sum()),
        "val_rows": int(va.sum()), "val_positives_injection_only": int(y_inj[va].sum()),
        "supplied_labels_added_on_train": labels_on_train,
        "features": MODEL_FEATURES,
        "label_source": "injected episodes"
        + (" + supplied labels on train split only" if labels_on_train else ""),
        "leakage_protocol": (
            "Early stopping and class-weight selection use injection labels on the validation "
            "split only. Supplied public labels never mark validation rows."
        ),
    }

    options = _class_weight_options(cfg["training"].get("class_weight", "auto"), n_pos, n_neg)
    # Val targets for model selection / early stopping: injection only (y_inj), not public labels.
    y_va_stop = y_inj[va]
    can_compare = va.any() and y_va_stop.any()
    if not can_compare:
        options = options[:1]
    stat_risk_va = statistical_score(p_inj.loc[va])[1] if can_compare else None
    by_hybrid = cfg["ranking"].get("primary_detector", "auto") in ("hybrid", "auto")
    fitted = {}
    for name, spw in options:
        model, kind = _make_model(spw)
        _fit(model, kind, X[tr], y_all[tr], X[va], y_va_stop)
        entry = {"scale_pos_weight": round(spw, 3)}
        if can_compare:
            from sklearn.metrics import average_precision_score
            prob = model.predict_proba(X[va])[:, 1]
            entry["val_ap_supervised"] = float(average_precision_score(y_va_stop, prob))
            entry["val_ap_hybrid"] = float(average_precision_score(y_va_stop, 0.5 * (stat_risk_va + 100 * prob)))
        fitted[name] = (model, kind, entry)

    metric = "val_ap_hybrid" if by_hybrid else "val_ap_supervised"
    chosen = options[0][0]
    if len(fitted) > 1:
        base = fitted["none"][2][metric]
        for name, (_, _, e) in fitted.items():
            # a weighted model must beat the unweighted one by a clear margin, not by noise
            if name != "none" and e[metric] > base + 0.002 and e[metric] >= fitted[chosen][2][metric]:
                chosen = name
    model, kind, entry = fitted[chosen]
    info["kind"] = kind
    info["class_weight"] = {
        "chosen": chosen,
        "selection_metric": metric if len(fitted) > 1 else "n/a",
        "selected_on": "injected episodes on validation split (no public labels)",
        "candidates": {n: e for n, (_, _, e) in fitted.items()},
    }
    if "val_ap_supervised" in entry:
        info["val_average_precision_injected"] = entry["val_ap_supervised"]
    if kind == "lightgbm":
        info["best_iteration"] = int(model.best_iteration_ or model.n_estimators)
        info["lightgbm_deterministic"] = dict(_LGBM_DETERMINISTIC)
        imp = pd.Series(model.booster_.feature_importance("gain"), index=MODEL_FEATURES)
        info["feature_importance_gain"] = (imp / imp.sum()).sort_values(ascending=False).round(4).to_dict()
    log.info("Supervised detector: %s", {k: v for k, v in info.items() if k not in ("features", "feature_importance_gain")})
    return model, info


def _class_weight_options(setting, n_pos: int, n_neg: int) -> list[tuple[str, float]]:
    """'none', 'balanced' (neg/pos), a number, or 'auto' (try none and balanced, keep the better on validation)."""
    balanced = max(n_neg / max(n_pos, 1), 1.0)
    if setting in (None, "none", 1, 1.0):
        return [("none", 1.0)]
    if setting == "balanced":
        return [("balanced", balanced)]
    if setting == "auto":
        return [("none", 1.0), ("balanced", balanced)]
    return [(f"x{float(setting):g}", float(setting))]


def _fit(model, kind, X_tr, y_tr, X_va, y_va) -> None:
    if kind == "lightgbm":
        import lightgbm as lgb
        import warnings
        warnings.filterwarnings("ignore", message=".*eval_set.*deprecated.*")
        if len(X_va) and np.asarray(y_va).any():
            model.fit(X_tr, y_tr, eval_set=[(X_va, y_va)], eval_metric="average_precision",
                      callbacks=[lgb.early_stopping(60, verbose=False)])
        else:
            model.fit(X_tr, y_tr)
    else:
        model.fit(X_tr, y_tr)
