"""Safe on-disk model artifacts (no pickle in the submission tree).

Demand: JSON sidecar + LightGBM ``demand_lgbm.txt``.
Supervised (pre-70): ``pre70/PhantomGuard_Model.txt`` + schema JSON.
Optional legacy ``*.pkl`` is loaded only if present locally after a fetch (never required in zip).
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import numpy as np

log = logging.getLogger(__name__)

DEMAND_JSON = "demand_state.json"
DEMAND_LGBM_TXT = "demand_lgbm.txt"
SUPERVISED_META = "supervised_meta.json"


class _BoosterPredict:
    """Minimal stand-in for LGBMRegressor.predict used by demand_forecasting."""

    def __init__(self, booster: Any):
        self.booster_ = booster

    def predict(self, X):  # noqa: ANN001
        return np.asarray(self.booster_.predict(X), dtype=float)


def _jsonable(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {str(k): _jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_jsonable(v) for v in obj]
    if isinstance(obj, (np.floating, float)):
        return float(obj)
    if isinstance(obj, (np.integer, int)):
        return int(obj)
    if isinstance(obj, np.ndarray):
        return obj.tolist()
    if obj is None or isinstance(obj, (str, bool)):
        return obj
    return str(obj)


def save_demand_state(state: dict, dest_dir: Path) -> None:
    """Write demand state without pickle (JSON + optional LightGBM text)."""
    dest_dir = Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        "factors": _jsonable(state.get("factors") or {}),
        "categories": list(state.get("categories") or []),
        "stores": list(state.get("stores") or []),
        "choice": state.get("choice"),
        "comparison": _jsonable(state.get("comparison") or {}),
        "dispersion": _jsonable(state.get("dispersion") or {}),
        "has_lgbm": "lgbm" in state and state.get("lgbm") is not None,
    }
    (dest_dir / DEMAND_JSON).write_text(json.dumps(payload, indent=2), encoding="utf-8")
    model = state.get("lgbm")
    if model is not None:
        out = dest_dir / DEMAND_LGBM_TXT
        booster = getattr(model, "booster_", None)
        if booster is not None and hasattr(booster, "save_model"):
            booster.save_model(str(out))
        elif hasattr(model, "save_model"):
            model.save_model(str(out))
        else:
            log.warning("demand lgbm present but cannot export text model; skip %s", out.name)


def load_demand_state(dest_dir: Path) -> dict:
    """Load demand state from safe artifacts (or legacy pickle if present)."""
    dest_dir = Path(dest_dir)
    safe = dest_dir / DEMAND_JSON
    legacy = dest_dir / "demand_state.pkl"
    if safe.exists():
        payload = json.loads(safe.read_text(encoding="utf-8"))
        state = {
            "factors": payload.get("factors") or {},
            "categories": list(payload.get("categories") or []),
            "stores": list(payload.get("stores") or []),
            "choice": payload.get("choice") or "statistical",
            "comparison": payload.get("comparison") or {},
            "dispersion": payload.get("dispersion") or {},
        }
        txt = dest_dir / DEMAND_LGBM_TXT
        if payload.get("has_lgbm") and txt.exists():
            import lightgbm as lgb

            state["lgbm"] = _BoosterPredict(lgb.Booster(model_file=str(txt)))
        elif state["choice"] == "lightgbm" and not txt.exists():
            log.warning("demand choice=lightgbm but %s missing; falling back to statistical", txt.name)
            state["choice"] = "statistical"
        return state
    if legacy.exists():
        import pickle

        log.warning("Loading legacy demand_state.pkl (prefer JSON+txt via fetch/ship scripts)")
        with open(legacy, "rb") as fh:
            return pickle.load(fh)
    raise FileNotFoundError(
        f"Demand artifacts missing under {dest_dir} "
        f"(need {DEMAND_JSON} or legacy demand_state.pkl). "
        f"Run: py -3.11 scripts/fetch_shipped_models.py --from-dir <trained_models_dir>"
    )


def save_supervised_pre70(dest_dir: Path, *, model_txt: Path, schema_json: Path, meta: dict) -> None:
    dest_dir = Path(dest_dir)
    pre70 = dest_dir / "pre70"
    pre70.mkdir(parents=True, exist_ok=True)
    import shutil

    dst_model = pre70 / "PhantomGuard_Model.txt"
    dst_schema = pre70 / "PhantomGuard_Feature_Schema.json"
    if Path(model_txt).resolve() != dst_model.resolve():
        shutil.copy2(model_txt, dst_model)
    if Path(schema_json).resolve() != dst_schema.resolve():
        shutil.copy2(schema_json, dst_schema)
    (dest_dir / SUPERVISED_META).write_text(json.dumps(_jsonable(meta), indent=2), encoding="utf-8")


def load_supervised_model(dest_dir: Path):
    """Load supervised model: prefer pre-70 text booster; optional legacy pickle."""
    dest_dir = Path(dest_dir)
    pre70_txt = dest_dir / "pre70" / "PhantomGuard_Model.txt"
    schema = dest_dir / "pre70" / "PhantomGuard_Feature_Schema.json"
    if pre70_txt.exists() and schema.exists():
        from .pre70_adapter import Pre70BoosterModel, load_booster, load_schema

        sch = load_schema(schema)
        return Pre70BoosterModel(load_booster(pre70_txt), feature_names=list(sch["features"]))
    legacy = dest_dir / "supervised.pkl"
    if legacy.exists():
        import pickle

        log.warning("Loading legacy supervised.pkl (prefer pre70/*.txt)")
        with open(legacy, "rb") as fh:
            return pickle.load(fh)
    return None
