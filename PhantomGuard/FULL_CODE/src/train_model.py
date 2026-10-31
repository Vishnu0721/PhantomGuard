"""Supervised detector trained on injected phantom episodes (never on hidden evaluation labels).

Training rows: candidate rows in the training split of the injected panel. Validation rows (for early
stopping and development metrics): candidate rows in the validation split, labelled by **injection
only**. Rows without an injected episode are treated as negatives; some may be real, unlabelled
phantoms (positive-unlabelled noise).

If legitimately supplied training labels exist (dataset.labels.training_labels_path) they are added
as extra positives **only on the train split**. They must not drive early stopping or class-weight
selection on the same calendar window used for published public-label scores (TalentAP public
dev_truth falls entirely in the val window, so it is ignored for fitting under this rule).

Phase 5 (optional upgrades, still leakage-safe):
  * New ranking features live in MODEL_FEATURES (built without labels).
  * Hybrid supervised weight is chosen on injection-val store-day P@K — never on public-dev.
  * Optional LambdaRank / graded-LTR experiments train a ranker on store-day groups and keep it
    only if it beats the binary classifier on the same injection metric. Default remains binary.
  * Optional early-day sample weights on injection positives (never on public/hidden val labels).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from .anomaly_detection import (
    DEFAULT_HYBRID_SUPERVISED_WEIGHT,
    blend_hybrid,
    clip_hybrid_weight,
    predict_score_01,
    statistical_score,
)
from .feature_engineering import MODEL_FEATURES
from .utils import get_logger

log = get_logger()


def injection_episode_day_index(p: pd.DataFrame) -> np.ndarray:
    """0-based day within an injected episode; -1 when not on an injection run.

    Uses inj_episode only (leakage-safe). Public/hidden labels are never consulted.
    """
    n = len(p)
    day = np.full(n, -1, dtype=np.int32)
    if "inj_episode" not in p.columns or "date" not in p.columns:
        return day
    eid = p["inj_episode"].to_numpy()
    mask = eid >= 0
    if not mask.any():
        return day
    dates = pd.to_datetime(p["date"])
    tmp = pd.DataFrame(
        {
            "eid": eid[mask],
            "date": dates[mask].to_numpy(),
            "i": np.flatnonzero(mask),
        }
    )
    start = tmp.groupby("eid", sort=False)["date"].transform("min")
    day[mask] = (pd.to_datetime(tmp["date"]) - pd.to_datetime(start)).dt.days.to_numpy(dtype=np.int32)
    return day


def early_sample_weights(p: pd.DataFrame, y: np.ndarray, cfg: dict) -> np.ndarray | None:
    """Up-weight early days of injected positives. Negatives stay weight 1.0."""
    block = (cfg.get("training") or {}).get("early_label_weight") or {}
    if not block.get("enabled"):
        return None
    max_day = int(block.get("max_day", 3))
    w_early = float(block.get("weight", 2.5))
    w_early = float(np.clip(w_early, 1.0, 5.0))
    day = injection_episode_day_index(p)
    w = np.ones(len(p), dtype=float)
    pos_early = (np.asarray(y) > 0) & (day >= 0) & (day < max_day)
    w[pos_early] = w_early
    return w


def graded_relevance_from_injection(p: pd.DataFrame, y_inj: np.ndarray) -> np.ndarray:
    """Graded relevance 0–3 from injection timing + ops urgency (no public labels).

    0 = negative; 1 = late/slow injection; 2 = mid-run; 3 = early + urgent (fast/promo/surprise).
    """
    y = np.asarray(y_inj).astype(int)
    rel = np.zeros(len(p), dtype=np.int32)
    pos = y > 0
    if not pos.any():
        return rel
    day = injection_episode_day_index(p)
    band = (
        p["velocity_band"].astype(str).to_numpy()
        if "velocity_band" in p.columns
        else np.array([""] * len(p), dtype=object)
    )
    promo = (
        pd.to_numeric(p["promo_days_in_streak"], errors="coerce").to_numpy(dtype=float)
        if "promo_days_in_streak" in p.columns
        else np.zeros(len(p))
    )
    if "promo_flag" in p.columns:
        promo = np.maximum(promo, p["promo_flag"].to_numpy().astype(float))
    surprise = (
        pd.to_numeric(p["surprise"], errors="coerce").to_numpy(dtype=float)
        if "surprise" in p.columns
        else np.zeros(len(p))
    )

    rel[pos] = 1
    mid = pos & (day >= 0) & (day <= 5)
    rel[mid] = np.maximum(rel[mid], 2)
    early = pos & (day >= 0) & (day <= 2)
    urgent = early & ((band == "fast") | (np.nan_to_num(promo) >= 1) | (np.nan_to_num(surprise) >= 2.0))
    rel[urgent] = 3
    return rel


# LightGBM: pin behaviour across machines (docs: set deterministic with force_col_wise / force_row_wise).
_LGBM_DETERMINISTIC = dict(
    deterministic=True,
    force_col_wise=True,
    random_state=0,
)

# Coarse grid for hybrid blend; selected on injection val only.
_HYBRID_WEIGHT_GRID = (0.35, 0.45, 0.50, 0.55, 0.65)


def _make_classifier(scale_pos_weight: float = 1.0, *, backend: str = "lightgbm"):
    """E5 bake-off hook: lightgbm (default) | xgboost | catboost | sklearn_hgb.

    Missing optional deps fall back to LightGBM then HistGradientBoosting — never crash the pipeline.
    """
    backend = (backend or "lightgbm").strip().lower()
    if backend == "xgboost":
        try:
            from xgboost import XGBClassifier

            return XGBClassifier(
                n_estimators=500,
                learning_rate=0.05,
                max_depth=7,
                min_child_weight=30,
                subsample=0.8,
                colsample_bytree=0.8,
                reg_lambda=1.0,
                scale_pos_weight=scale_pos_weight,
                eval_metric="aucpr",
                random_state=0,
                n_jobs=4,
            ), "xgboost"
        except Exception as exc:  # pragma: no cover
            log.warning("xgboost unavailable (%s); falling back to lightgbm", exc)
            backend = "lightgbm"
    if backend == "catboost":
        try:
            from catboost import CatBoostClassifier

            return CatBoostClassifier(
                iterations=500,
                learning_rate=0.05,
                depth=7,
                min_data_in_leaf=30,
                l2_leaf_reg=3.0,
                loss_function="Logloss",
                eval_metric="PRAUC",
                auto_class_weights="Balanced" if scale_pos_weight != 1.0 else None,
                verbose=False,
                random_seed=0,
            ), "catboost"
        except Exception as exc:  # pragma: no cover
            log.warning("catboost unavailable (%s); falling back to lightgbm", exc)
            backend = "lightgbm"
    if backend == "lightgbm":
        try:
            import lightgbm as lgb

            return lgb.LGBMClassifier(
                n_estimators=800,
                learning_rate=0.03,
                num_leaves=31,
                min_child_samples=80,
                subsample=0.8,
                subsample_freq=1,
                colsample_bytree=0.8,
                reg_lambda=1.0,
                scale_pos_weight=scale_pos_weight,
                verbose=-1,
                **_LGBM_DETERMINISTIC,
            ), "lightgbm"
        except Exception:  # pragma: no cover
            backend = "sklearn_hgb"
    from sklearn.ensemble import HistGradientBoostingClassifier

    return HistGradientBoostingClassifier(max_iter=400, learning_rate=0.05, random_state=0), "sklearn_hgb"


def _make_ranker(top_k: int = 20, *, label_gain: list[int] | None = None):
    """LambdaRank focused near Top-K. Relevance from injection (binary or graded)."""
    import lightgbm as lgb

    trunc = int(max(top_k + 3, 10))
    gains = label_gain if label_gain is not None else [0, 1]
    model = lgb.LGBMRanker(
        objective="lambdarank",
        n_estimators=400,
        learning_rate=0.05,
        num_leaves=31,
        min_child_samples=40,
        subsample=0.8,
        subsample_freq=1,
        colsample_bytree=0.8,
        reg_lambda=1.0,
        lambdarank_truncation_level=trunc,
        label_gain=gains,
        verbose=-1,
        **_LGBM_DETERMINISTIC,
    )
    model._phantomguard_kind = "lightgbm_ranker"
    return model, "lightgbm_ranker"


def train_supervised(p_inj: pd.DataFrame, cfg: dict, extra_labels: pd.DataFrame | None = None):
    y_inj = p_inj["inj_label"].to_numpy().astype(int)
    y_all = y_inj.copy()
    labels_on_train = 0
    if extra_labels is not None and len(extra_labels):
        key = pd.MultiIndex.from_frame(p_inj[["date", "store_id", "sku_id"]].astype({"store_id": str, "sku_id": str}))
        lab = pd.MultiIndex.from_frame(extra_labels[["date", "store_id", "sku_id"]])
        match = np.asarray(key.isin(lab), dtype=bool)
        train_mask_rows = p_inj["split"].to_numpy() == "train"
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
    feats = [c for c in MODEL_FEATURES if c in p_inj.columns]
    X = p_inj[feats].astype(float)
    n_pos, n_neg = int(y_all[tr].sum()), int((1 - y_all[tr]).sum())
    if n_pos < 20:
        log.warning("Only %d positive training rows; supervised detector disabled", n_pos)
        return None, {"status": "disabled", "reason": f"only {n_pos} positive rows"}
    top_k = int(cfg.get("ranking", {}).get("top_k", 20))
    info = {
        "status": "trained",
        "train_rows": int(tr.sum()),
        "train_positives": n_pos,
        "excluded_unreliable_negatives": int((unreliable & cand & (split != "test")).sum()),
        "val_rows": int(va.sum()),
        "val_positives_injection_only": int(y_inj[va].sum()),
        "supplied_labels_added_on_train": labels_on_train,
        "features": feats,
        "label_source": "injected episodes" + (" + supplied labels on train split only" if labels_on_train else ""),
        "leakage_protocol": (
            "Early stopping, class-weight, hybrid-weight, and optional ranker selection use "
            "injection labels on the validation split only. Supplied public labels never mark "
            "validation rows or drive Phase-5 gates."
        ),
        "phase5": {
            "ranking_features": [f for f in ("anomaly_ratio", "promo_pressure", "missed_units_per_day") if f in feats],
            "objective_requested": str(cfg.get("training", {}).get("objective", "binary")),
        },
    }

    options = _class_weight_options(cfg["training"].get("class_weight", "auto"), n_pos, n_neg)
    # Val targets for model selection / early stopping: injection only (y_inj), not public labels.
    y_va_stop = y_inj[va]
    can_compare = va.any() and y_va_stop.any()
    if not can_compare:
        options = options[:1]
    stat_risk_va = statistical_score(p_inj.loc[va])[1] if can_compare else None
    by_hybrid = cfg["ranking"].get("primary_detector", "auto") in ("hybrid", "auto")
    # Phase B: early-day weights on injection positives only (train rows).
    sw_all = early_sample_weights(p_inj, y_all, cfg)
    sw_tr = sw_all[tr] if sw_all is not None else None
    if sw_tr is not None:
        info["phase5"]["early_label_weight"] = {
            "enabled": True,
            "max_day": int((cfg.get("training") or {}).get("early_label_weight", {}).get("max_day", 3)),
            "weight": float((cfg.get("training") or {}).get("early_label_weight", {}).get("weight", 2.5)),
            "n_train_upweighted": int((sw_tr > 1.0 + 1e-9).sum()),
            "label_source": "injected episodes only",
        }
    else:
        info["phase5"]["early_label_weight"] = {"enabled": False}
    clf_backend = str(cfg.get("training", {}).get("classifier_backend", "lightgbm"))
    info["classifier_backend_requested"] = clf_backend
    fitted = {}
    for name, spw in options:
        model, kind = _make_classifier(spw, backend=clf_backend)
        _fit_classifier(model, kind, X[tr], y_all[tr], X[va], y_va_stop, sample_weight=sw_tr)
        entry = {"scale_pos_weight": round(spw, 3)}
        if can_compare:
            from sklearn.metrics import average_precision_score

            prob = predict_score_01(model, X[va])
            entry["val_ap_supervised"] = float(average_precision_score(y_va_stop, prob))
            entry["val_ap_hybrid"] = float(
                average_precision_score(y_va_stop, blend_hybrid(stat_risk_va, 100.0 * prob, 0.5))
            )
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

    # ---- Phase 5: hybrid weight on injection store-day P@K (not public-dev) ----
    hybrid_w = DEFAULT_HYBRID_SUPERVISED_WEIGHT
    hybrid_grid_report: dict = {}
    if can_compare and by_hybrid:
        hybrid_w, hybrid_grid_report = _select_hybrid_weight(
            p_inj.loc[va],
            y_inj[va],
            model,
            top_k=top_k,
            fixed=cfg.get("ranking", {}).get("hybrid_supervised_weight"),
        )
    info["hybrid_supervised_weight"] = hybrid_w
    info["hybrid_weight_selection"] = hybrid_grid_report

    # ---- Phase 5/C optional: LambdaRank / graded-LTR vs binary on injection P@K ----
    objective = str(cfg.get("training", {}).get("objective", "binary")).lower().strip()
    info["phase5"]["objective_effective"] = "binary"
    if objective in ("lambdarank_experiment", "graded_lambdarank_experiment") and kind.startswith("lightgbm"):
        graded = objective == "graded_lambdarank_experiment"
        try:
            y_rank_tr = graded_relevance_from_injection(p_inj, y_all) if graded else y_all
            graded_relevance_from_injection(p_inj, y_inj) if graded else y_inj
            ranker, ranker_kind, ranker_report = _try_lambdarank(
                p_inj,
                X,
                y_rank_tr,
                y_inj,
                tr,
                va,
                binary_model=model,
                top_k=top_k,
                label_gain=[0, 1, 3, 7] if graded else [0, 1],
                graded=graded,
            )
        except Exception as exc:  # pragma: no cover - defensive
            log.warning("LambdaRank experiment skipped: %s", exc)
            ranker, ranker_kind, ranker_report = None, None, {"status": "error", "error": str(exc)}
        info["phase5"]["lambdarank"] = ranker_report
        if ranker is not None and ranker_report.get("kept"):
            model, kind = ranker, ranker_kind
            info["kind"] = kind
            info["phase5"]["objective_effective"] = "graded_lambdarank" if graded else "lambdarank"
            if can_compare and by_hybrid:
                hybrid_w, hybrid_grid_report = _select_hybrid_weight(
                    p_inj.loc[va],
                    y_inj[va],
                    model,
                    top_k=top_k,
                    fixed=cfg.get("ranking", {}).get("hybrid_supervised_weight"),
                )
                info["hybrid_supervised_weight"] = hybrid_w
                info["hybrid_weight_selection"] = hybrid_grid_report
    elif objective not in ("binary", "lambdarank_experiment", "graded_lambdarank_experiment", "", "none"):
        log.warning("Unknown training.objective=%r; using binary", objective)

    if kind.startswith("lightgbm"):
        info["best_iteration"] = int(getattr(model, "best_iteration_", None) or getattr(model, "n_estimators", 0))
        info["lightgbm_deterministic"] = dict(_LGBM_DETERMINISTIC)
        try:
            booster = model.booster_
            names = list(booster.feature_name())
            imp = pd.Series(booster.feature_importance("gain"), index=names)
            info["feature_importance_gain"] = (imp / imp.sum()).sort_values(ascending=False).round(4).to_dict()
        except Exception:  # pragma: no cover
            pass
    log.info(
        "Supervised detector: %s", {k: v for k, v in info.items() if k not in ("features", "feature_importance_gain")}
    )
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


def _fit_classifier(model, kind, X_tr, y_tr, X_va, y_va, sample_weight=None) -> None:
    if kind == "lightgbm":
        import warnings

        import lightgbm as lgb

        warnings.filterwarnings("ignore", message=".*eval_set.*deprecated.*")
        fit_kw = {}
        if sample_weight is not None:
            fit_kw["sample_weight"] = sample_weight
        if len(X_va) and np.asarray(y_va).any():
            model.fit(
                X_tr,
                y_tr,
                eval_set=[(X_va, y_va)],
                eval_metric="average_precision",
                callbacks=[lgb.early_stopping(60, verbose=False)],
                **fit_kw,
            )
        else:
            model.fit(X_tr, y_tr, **fit_kw)
    else:
        if sample_weight is not None:
            model.fit(X_tr, y_tr, sample_weight=sample_weight)
        else:
            model.fit(X_tr, y_tr)


def injection_store_day_precision_at_k(
    frame: pd.DataFrame,
    scores: np.ndarray,
    y: np.ndarray,
    k: int = 20,
) -> float:
    """Mean hits/k over store-days that have ≥1 injection positive among candidates.

    Used only with injection labels (train selection). Not for public-dev publishing.
    """
    if frame is None or len(frame) == 0:
        return 0.0
    df = pd.DataFrame(
        {
            "date": pd.to_datetime(frame["date"]).to_numpy(),
            "store_id": frame["store_id"].astype(str).to_numpy(),
            "score": np.asarray(scores, dtype=float),
            "y": np.asarray(y, dtype=int),
        }
    )
    # Only store-days with at least one labelled positive contribute (avoids diluting with empty days).
    has_pos = df.groupby(["date", "store_id"], sort=False)["y"].transform("max") > 0
    df = df.loc[has_pos]
    if df.empty:
        return 0.0
    parts = []
    for _, g in df.groupby(["date", "store_id"], sort=False):
        top = g.nlargest(min(k, len(g)), "score", keep="all")
        # Deterministic tie-break already in nlargest keep=all then head
        top = top.head(k)
        parts.append(float(top["y"].sum()) / float(k))
    return float(np.mean(parts)) if parts else 0.0


def _select_hybrid_weight(
    va_frame: pd.DataFrame,
    y_va: np.ndarray,
    model,
    *,
    top_k: int,
    fixed=None,
) -> tuple[float, dict]:
    """Pick hybrid weight maximizing injection store-day P@K (or honour a config fixed weight)."""
    if fixed is not None:
        w = clip_hybrid_weight(fixed)
        return w, {"status": "fixed_from_config", "weight": w, "selected_on": "config override"}
    stat_risk = statistical_score(va_frame)[1]
    sup_risk = 100.0 * predict_score_01(model, va_frame)
    grid = {}
    best_w, best_p = DEFAULT_HYBRID_SUPERVISED_WEIGHT, -1.0
    for w in _HYBRID_WEIGHT_GRID:
        hybrid = blend_hybrid(stat_risk, sup_risk, w)
        p_at = injection_store_day_precision_at_k(va_frame, hybrid, y_va, k=top_k)
        grid[str(w)] = round(p_at, 6)
        # Prefer closer-to-0.5 on ties to avoid extreme blends from noise.
        if p_at > best_p + 1e-9 or (abs(p_at - best_p) <= 1e-9 and abs(w - 0.5) < abs(best_w - 0.5)):
            best_w, best_p = w, p_at
    return best_w, {
        "status": "selected",
        "weight": best_w,
        "val_injection_store_day_p_at_k": round(best_p, 6),
        "grid": grid,
        "selected_on": "injected episodes on validation split (no public labels)",
        "metric": f"mean hits/{top_k} over store-days with ≥1 injection positive",
    }


def _group_sizes(dates, stores) -> np.ndarray:
    """LightGBM group vector: consecutive identical (date, store) block sizes."""
    key = pd.Series(list(zip(pd.to_datetime(dates), pd.Series(stores).astype(str), strict=False)))
    # Assume already sorted by key
    sizes = key.groupby(key, sort=False).size().to_numpy(dtype=int)
    return sizes


def _prepare_rank_blocks(frame: pd.DataFrame, X: pd.DataFrame, y: np.ndarray, mask: np.ndarray):
    """Sort candidates by (date, store) and build group sizes. Drop singleton groups."""
    sub = frame.loc[mask, ["date", "store_id"]].copy()
    sub["_i"] = np.flatnonzero(mask)
    sub = sub.sort_values(["date", "store_id", "_i"])
    sizes = _group_sizes(sub["date"], sub["store_id"])
    # Drop groups with < 2 rows (LambdaRank needs pairs within a query).
    keep_rows = []
    offset = 0
    kept_sizes = []
    idxs = sub["_i"].to_numpy()
    for g in sizes:
        block = idxs[offset : offset + g]
        offset += g
        if g >= 2:
            keep_rows.append(block)
            kept_sizes.append(int(g))
    if not keep_rows:
        return None, None, None
    order = np.concatenate(keep_rows)
    return X.iloc[order], y[order], np.asarray(kept_sizes, dtype=int)


def _try_lambdarank(
    p_inj,
    X,
    y_rank,
    y_inj,
    tr,
    va,
    *,
    binary_model,
    top_k: int,
    label_gain: list[int] | None = None,
    graded: bool = False,
):
    """Train LGBMRanker on injection groups; keep only if injection P@K beats binary hybrid@0.5.

    y_rank may be binary or graded; gate metric always uses binary injection hits (y_inj).
    """
    import warnings

    import lightgbm as lgb

    X_tr, y_tr, g_tr = _prepare_rank_blocks(p_inj, X, y_rank, tr)
    # Val relevance for early stopping: graded if training graded, else injection binary.
    y_va_rel = graded_relevance_from_injection(p_inj, y_inj) if graded else y_inj
    X_va, y_va, g_va = _prepare_rank_blocks(p_inj, X, y_va_rel, va)
    report = {
        "status": "trained",
        "graded": bool(graded),
        "train_groups": int(len(g_tr)) if g_tr is not None else 0,
        "val_groups": int(len(g_va)) if g_va is not None else 0,
        "kept": False,
    }
    if X_tr is None or g_tr is None or int((y_tr > 0).sum()) < 20:
        report["status"] = "skipped"
        report["reason"] = "insufficient grouped train positives"
        return None, None, report

    ranker, kind = _make_ranker(top_k, label_gain=label_gain)
    warnings.filterwarnings("ignore", message=".*eval_set.*deprecated.*")
    if X_va is not None and g_va is not None and (y_va > 0).any():
        ranker.fit(
            X_tr,
            y_tr.astype(int),
            group=g_tr,
            eval_set=[(X_va, y_va.astype(int))],
            eval_group=[g_va],
            eval_at=[top_k],
            callbacks=[lgb.early_stopping(40, verbose=False)],
        )
    else:
        ranker.fit(X_tr, y_tr.astype(int), group=g_tr)

    # Compare on full val candidates (not only grouped), injection labels only.
    va_frame = p_inj.loc[va]
    y_va_full = y_inj[va]
    stat_risk = statistical_score(va_frame)[1]
    bin_risk = 100.0 * predict_score_01(binary_model, va_frame)
    rank_risk = 100.0 * predict_score_01(ranker, va_frame)
    p_bin = injection_store_day_precision_at_k(
        va_frame,
        blend_hybrid(stat_risk, bin_risk, 0.5),
        y_va_full,
        k=top_k,
    )
    p_rank = injection_store_day_precision_at_k(
        va_frame,
        blend_hybrid(stat_risk, rank_risk, 0.5),
        y_va_full,
        k=top_k,
    )
    report["val_injection_store_day_p_at_k_binary_hybrid"] = round(p_bin, 6)
    report["val_injection_store_day_p_at_k_ranker_hybrid"] = round(p_rank, 6)
    # Require a clear margin so noise does not flip the shipped objective.
    margin = 0.002
    report["kept"] = bool(p_rank > p_bin + margin)
    report["margin_required"] = margin
    if report["kept"]:
        log.info(
            "%s kept: injection P@%d %.4f > binary %.4f",
            "Graded-LTR" if graded else "LambdaRank",
            top_k,
            p_rank,
            p_bin,
        )
        return ranker, kind, report
    log.info(
        "%s rejected: injection P@%d %.4f <= binary %.4f + margin",
        "Graded-LTR" if graded else "LambdaRank",
        top_k,
        p_rank,
        p_bin,
    )
    return None, None, report
