"""Adapter for the external pre-70 LightGBM pack (30-feature schema + Booster).

The pack's training window is the public-dev window and its positives largely overlap
``dev_truth.csv``. Scoring that same window with the shipped pack booster is therefore
**label-leaked** for promotion decisions. Use this module only for gated experiments
under ``runs/.../models_pre70/`` — never overwrite ``models/shipped/``.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import lightgbm as lgb
import numpy as np
import pandas as pd

PRE70_FEATURES = [
    "store_id",
    "sku_id",
    "units_sold",
    "on_hand_eod",
    "on_promo",
    "stock_prev",
    "sales_prev",
    "promo_prev",
    "sales_7d",
    "sales_28d",
    "zero_sales_7d",
    "zero_sales_28d",
    "category",
    "sub_category",
    "brand",
    "pack_size",
    "unit_price_inr",
    "unit_cost_inr",
    "unit_margin_inr",
    "shelf_life_class",
    "case_pack",
    "format",
    "size_sqft",
    "city",
    "state",
    "city_tier",
    "region",
    "dayofweek",
    "month",
    "day",
]

PRE70_CATEGORICAL = [
    "store_id",
    "sku_id",
    "category",
    "sub_category",
    "brand",
    "pack_size",
    "shelf_life_class",
    "format",
    "city",
    "state",
    "region",
]

LEAKAGE_NOTE = (
    "pre-70 pack positives ⊂ public-dev labels (same 2026-06-04→2026-09-02 window). "
    "Scoring this window with the pack booster or a model trained on pack targets is "
    "label-leaked relative to a held-out protocol. Official numbers are locked via "
    "training.pre70_lock once promoted."
)

PRE70_KIND = "pre70_booster"


def is_pre70_model(model: Any) -> bool:
    if model is None:
        return False
    if getattr(model, "_phantomguard_kind", "") == PRE70_KIND:
        return True
    return type(model).__name__ == "Pre70BoosterModel"


def default_pack_dir() -> Path | None:
    """Resolve pack dir without hard-coded machine paths (guidelines rule 2).

    Order: ``PHANTOMGUARD_PRE70_PACK`` env → ``runs/official/models/pre70`` →
    ``models/shipped/pre70`` (schema/model only; data may still be required).
    """
    import os

    env = (os.environ.get("PHANTOMGUARD_PRE70_PACK") or "").strip()
    if env:
        p = Path(env)
        if p.is_dir():
            return p
    here = Path(__file__).resolve().parents[1]
    for cand in (
        here / "runs" / "official" / "models" / "pre70",
        here / "models" / "shipped" / "pre70",
        here / "models" / "pre70_freeze" / "LATEST" / "pre70",
    ):
        if cand.is_dir() and (cand / "PhantomGuard_Feature_Schema.json").exists():
            return cand
    return None


def resolve_pack_paths(pack_dir: Path | str | None = None) -> dict[str, Path]:
    root = Path(pack_dir) if pack_dir else default_pack_dir()
    if root is None or not Path(root).is_dir():
        raise FileNotFoundError(
            "pre-70 pack directory not found. Set PHANTOMGUARD_PRE70_PACK or pass --pack-dir "
            "(expected PhantomGuard_Feature_Schema.json + model + training parquet)."
        )
    root = Path(root)
    schema = root / "PhantomGuard_Feature_Schema.json"
    model = root / "PhantomGuard_Model.txt"
    if not model.exists():
        alt = root / "phantomguard_lightgbm.txt"
        if alt.exists():
            model = alt
    data = root / "PhantomGuard_Training_Data.parquet"
    if not data.exists():
        csv = root / "PhantomGuard_Training_Data.csv"
        if csv.exists():
            data = csv
    missing = [n for n, p in (("schema", schema), ("model", model), ("data", data)) if not p.exists()]
    if missing:
        raise FileNotFoundError(f"pre-70 pack missing {missing} under {root}")
    return {"root": root, "schema": schema, "model": model, "data": data}


def load_schema(schema_path: Path | str) -> dict[str, Any]:
    blob = json.loads(Path(schema_path).read_text(encoding="utf-8"))
    feats = list(blob.get("features") or PRE70_FEATURES)
    cats = list(blob.get("categorical_columns") or PRE70_CATEGORICAL)
    raw_maps = blob.get("category_mappings") or {}
    # Schema stores ordered category lists (index = code), not {label: code} dicts.
    maps: dict[str, list[str]] = {}
    for c in cats:
        v = raw_maps.get(c)
        if isinstance(v, dict):
            # tolerate inverted dicts ordered by code
            items = sorted(((int(k) if str(k).isdigit() else k), str(val)) for k, val in v.items())
            if items and isinstance(items[0][0], int):
                maps[c] = [lab for _, lab in items]
            else:
                maps[c] = [str(k) for k, _ in items]
        elif isinstance(v, list):
            maps[c] = [str(x) for x in v]
        else:
            maps[c] = []
    return {"features": feats, "categorical_columns": cats, "category_mappings": maps}


def add_calendar_columns(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    dates = pd.to_datetime(out["date"])
    if "dayofweek" not in out.columns:
        out["dayofweek"] = dates.dt.dayofweek.astype(int)
    if "month" not in out.columns:
        out["month"] = dates.dt.month.astype(int)
    if "day" not in out.columns:
        out["day"] = dates.dt.day.astype(int)
    return out


def encode_feature_frame(df: pd.DataFrame, schema: dict[str, Any]) -> pd.DataFrame:
    """Build the exact 30-column matrix the pack booster expects (pandas categoricals)."""
    frame = add_calendar_columns(df)
    feats = schema["features"]
    cats = set(schema["categorical_columns"])
    maps = schema["category_mappings"]
    missing = [c for c in feats if c not in frame.columns and c not in ("dayofweek", "month", "day")]
    if missing:
        raise KeyError(f"pre-70 feature frame missing columns: {missing}")
    X = pd.DataFrame(index=frame.index)
    for c in feats:
        if c in cats:
            levels = list(maps.get(c) or [])
            X[c] = pd.Categorical(frame[c].astype(str), categories=levels)
        else:
            X[c] = pd.to_numeric(frame[c], errors="coerce")
    return X


def load_booster(model_path: Path | str) -> lgb.Booster:
    return lgb.Booster(model_file=str(model_path))


def predict_scores(booster: lgb.Booster, X: pd.DataFrame, batch_size: int = 200_000) -> np.ndarray:
    """Binary LightGBM scores in [0, 1]. Batched for large frames."""
    n = len(X)
    out = np.empty(n, dtype=float)
    if n == 0:
        return out
    for start in range(0, n, batch_size):
        stop = min(start + batch_size, n)
        out[start:stop] = np.asarray(booster.predict(X.iloc[start:stop]), dtype=float)
    return out


class Pre70BoosterModel:
    """Thin wrapper so predict_score_01-style call sites can use the pack booster.

    ``predict_proba`` returns shape (n, 2) with column 1 = positive score.
    Feature matrix must already be encoded via ``encode_feature_frame``.
    Do **not** pass a PhantomGuard scored_panel into ``predict_score_01`` — use
    ``apply_pre70_supervised_to_panel`` (join from pack features) instead.
    """

    def __init__(self, booster: lgb.Booster, feature_names: list[str] | None = None):
        self.booster_ = booster
        self.feature_name_ = list(feature_names or booster.feature_name())
        self._phantomguard_kind = PRE70_KIND

    def predict(self, X: pd.DataFrame | np.ndarray) -> np.ndarray:
        if isinstance(X, pd.DataFrame):
            return predict_scores(
                self.booster_, X[self.feature_name_] if set(self.feature_name_).issubset(X.columns) else X
            )
        return np.asarray(self.booster_.predict(X), dtype=float)

    def predict_proba(self, X: pd.DataFrame | np.ndarray) -> np.ndarray:
        pos = self.predict(X)
        pos = np.clip(pos, 0.0, 1.0)
        return np.column_stack([1.0 - pos, pos])


def load_training_frame(data_path: Path | str) -> pd.DataFrame:
    path = Path(data_path)
    if path.suffix.lower() == ".parquet":
        df = pd.read_parquet(path)
    else:
        df = pd.read_csv(path)
    df["date"] = pd.to_datetime(df["date"])
    for c in ("store_id", "sku_id"):
        if c in df.columns:
            df[c] = df[c].astype(str)
    return df


def candidate_mask(df: pd.DataFrame) -> np.ndarray:
    """Shelf-check style candidates: zero sales with positive recorded stock."""
    units = pd.to_numeric(df["units_sold"], errors="coerce").fillna(0).to_numpy()
    stock_col = "on_hand_eod" if "on_hand_eod" in df.columns else "on_hand"
    stock = pd.to_numeric(df[stock_col], errors="coerce").fillna(0).to_numpy()
    return (units <= 0) & (stock >= 1)


def install_pack_artifacts(pack_paths: dict[str, Path], dest: Path) -> dict[str, str]:
    """Copy pack model + schema into an experiment dir (never models/shipped)."""
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    model_dest = dest / "PhantomGuard_Model.txt"
    schema_dest = dest / "PhantomGuard_Feature_Schema.json"
    shutil.copy2(pack_paths["model"], model_dest)
    shutil.copy2(pack_paths["schema"], schema_dest)
    meta = {
        "source_pack": str(pack_paths["root"]),
        "model_file": model_dest.name,
        "schema_file": schema_dest.name,
        "leakage_note": LEAKAGE_NOTE,
        "ship_overwrite": False,
        "promote_gate_p20": 0.60,
    }
    (dest / "pre70_meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return meta


def rank_topk_simple(df: pd.DataFrame, score: np.ndarray, k: int = 20, cand: np.ndarray | None = None) -> pd.DataFrame:
    """Deterministic Top-K per store-day by score (no shelf routing)."""
    work = df[["date", "store_id", "sku_id"]].copy()
    work["store_id"] = work["store_id"].astype(str)
    work["sku_id"] = work["sku_id"].astype(str)
    work["score"] = np.asarray(score, dtype=float)
    work["risk_score"] = np.clip(work["score"] * 100.0, 0.0, 100.0)
    if cand is None:
        cand = candidate_mask(df)
    work = work.loc[np.asarray(cand, dtype=bool)].copy()
    work = work[np.isfinite(work["score"].to_numpy(dtype=float))]
    if work.empty:
        return work.assign(rank=pd.Series(dtype=int), confidence=pd.Series(dtype=float))
    work = work.sort_values(
        ["date", "store_id", "score", "sku_id"],
        ascending=[True, True, False, True],
        kind="mergesort",
    )
    work["rank"] = work.groupby(["date", "store_id"], sort=False).cumcount() + 1
    ranked = work[work["rank"] <= int(k)].copy()
    ranked["confidence"] = (ranked["risk_score"] / 100.0).clip(0, 1)
    ranked["reasons"] = "pre70 booster score"
    ranked["detector"] = "pre70"
    return ranked.reset_index(drop=True)


def label_overlap_report(pack_df: pd.DataFrame, truth_path: Path | str) -> dict[str, Any]:
    truth = pd.read_csv(truth_path)
    truth["date"] = pd.to_datetime(truth["date"])
    for c in ("store_id", "sku_id"):
        truth[c] = truth[c].astype(str)
    if "label_type" in truth.columns:
        truth = truth[truth["label_type"].astype(str).isin(["phantom", "misplaced", "delisted"])]
    pos = pack_df.loc[pack_df.get("target", 0).astype(int) == 1, ["date", "store_id", "sku_id"]].copy()
    pos["store_id"] = pos["store_id"].astype(str)
    pos["sku_id"] = pos["sku_id"].astype(str)
    t = truth[["date", "store_id", "sku_id"]].drop_duplicates()
    ov = pos.merge(t, on=["date", "store_id", "sku_id"], how="inner")
    return {
        "pack_positives": int(len(pos)),
        "truth_rows": int(len(t)),
        "overlap_rows": int(len(ov)),
        "pack_positives_in_truth_frac": round(float(len(ov) / len(pos)), 6) if len(pos) else None,
        "note": LEAKAGE_NOTE,
    }


def score_lookup_from_pack(
    booster: lgb.Booster,
    schema: dict[str, Any],
    pack_df: pd.DataFrame,
) -> pd.DataFrame:
    """Predict pack rows → (date, store_id, sku_id, pre70_score) lookup table."""
    X = encode_feature_frame(pack_df, schema)
    out = pack_df[["date", "store_id", "sku_id"]].copy()
    out["store_id"] = out["store_id"].astype(str)
    out["sku_id"] = out["sku_id"].astype(str)
    out["pre70_score"] = predict_scores(booster, X)
    return out


def apply_pre70_supervised_to_panel(
    panel: pd.DataFrame,
    score_keys: pd.DataFrame,
    hybrid_supervised_weight: float | None = 0.85,
) -> pd.DataFrame:
    """Join pre-70 scores onto a PhantomGuard panel and fill score/risk_supervised (+ hybrid).

    Does not rebuild PhantomGuard MODEL_FEATURES. Safe for inference when the booster
    cannot run on the scored_panel schema.
    """
    from .anomaly_detection import blend_hybrid, clip_hybrid_weight

    p = panel
    p["store_id"] = p["store_id"].astype(str)
    p["sku_id"] = p["sku_id"].astype(str)
    keys = score_keys.copy()
    keys["store_id"] = keys["store_id"].astype(str)
    keys["sku_id"] = keys["sku_id"].astype(str)
    if "pre70_score" not in keys.columns:
        raise KeyError("score_keys must include pre70_score")
    drop = [c for c in ("pre70_score",) if c in p.columns]
    if drop:
        p = p.drop(columns=drop)
    p = p.merge(keys[["date", "store_id", "sku_id", "pre70_score"]], on=["date", "store_id", "sku_id"], how="left")
    cand = p["candidate"].fillna(False).to_numpy() if "candidate" in p.columns else np.ones(len(p), dtype=bool)
    score = p["pre70_score"].to_numpy(dtype=float)
    use = cand & np.isfinite(score)
    p["score_supervised"] = np.where(use, score, np.nan)
    p["risk_supervised"] = np.where(use, np.clip(score * 100.0, 0.0, 100.0), np.nan)
    if "risk_statistical" in p.columns:
        w = clip_hybrid_weight(hybrid_supervised_weight)
        hybrid = blend_hybrid(
            p["risk_statistical"].to_numpy(dtype=float),
            p["risk_supervised"].to_numpy(dtype=float),
            w,
        )
        p["score_hybrid"] = np.where(use, hybrid, np.nan)
        p["risk_hybrid"] = np.where(use, np.round(hybrid, 1), np.nan)
    return p.drop(columns=["pre70_score"], errors="ignore")


def resolve_pre70_artifact_dirs(*candidates: Path | None) -> dict[str, Path] | None:
    """Find schema + model txt under shipped/pre70 or runs/.../models/pre70."""
    for root in candidates:
        if root is None:
            continue
        root = Path(root)
        schema = root / "PhantomGuard_Feature_Schema.json"
        model = root / "PhantomGuard_Model.txt"
        if schema.exists() and model.exists():
            return {"root": root, "schema": schema, "model": model}
    return None
