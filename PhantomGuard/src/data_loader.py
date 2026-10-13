"""Load the supplied files and map their columns to canonical names defined in the config.

Hidden evaluation labels are intentionally NOT loadable from here; see src/evaluation.py.
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

from .config import data_path, label_path
from .utils import get_logger

log = get_logger()

REQUIRED = {
    "sales": ["date", "store_id", "sku_id", "units_sold"],
    "inventory": ["date", "store_id", "sku_id", "on_hand"],
}
DATE_COLS = {"date", "start_date", "end_date"}
ID_COLS = {"store_id", "sku_id"}


class DataFileError(Exception):
    pass


def _read(path: Path) -> pd.DataFrame:
    if path.suffix.lower() == ".parquet":
        return pd.read_parquet(path)
    return pd.read_csv(path, low_memory=False)


def load_table(cfg: dict, key: str, required: bool = False) -> pd.DataFrame | None:
    spec = cfg["dataset"]["files"].get(key) or {}
    path = data_path(cfg, key)
    if path is None or not path.exists():
        if required:
            raise DataFileError(f"Required file for '{key}' not found: {path}")
        log.info("Optional table '%s' not supplied (%s)", key, path)
        return None
    raw = _read(path)
    mapping = spec.get("columns", {})
    missing = [canon for canon, src in mapping.items() if src not in raw.columns and canon in REQUIRED.get(key, [])]
    if missing:
        raise DataFileError(f"{path.name}: missing required columns {missing} (config maps {mapping})")
    rename = {src: canon for canon, src in mapping.items() if src in raw.columns}
    df = raw.rename(columns=rename)
    keep = [c for c in mapping if c in df.columns]
    extras = [c for c in ("is_synthetic",) if c in df.columns]
    df = df[keep + extras].copy()
    for c in ID_COLS & set(df.columns):
        df[c] = df[c].astype(str).str.strip()
    for c in DATE_COLS & set(df.columns):
        df[c] = pd.to_datetime(df[c], errors="coerce")
    df.attrs["source_path"] = str(path)
    df.attrs["raw_columns"] = list(raw.columns)
    return df


def load_all(cfg: dict) -> dict[str, pd.DataFrame | None]:
    tables = {
        "sales": load_table(cfg, "sales", required=True),
        "inventory": load_table(cfg, "inventory", required=True),
    }
    for key in ("promotions", "holidays", "stores", "products"):
        tables[key] = load_table(cfg, key)
    for name, df in tables.items():
        if df is not None:
            log.info("Loaded %-10s %9d rows from %s", name, len(df), Path(df.attrs["source_path"]).name)
    return tables


def load_training_labels(cfg: dict) -> pd.DataFrame | None:
    """Labels legitimately supplied for training (not the hidden evaluation labels)."""
    path = label_path(cfg, "training_labels_path")
    hidden = label_path(cfg, "hidden_eval_path")
    if path is None or not path.exists():
        return None
    if hidden is not None and path.resolve() == hidden.resolve():
        raise DataFileError("training_labels_path points to the hidden evaluation labels; refusing to load.")
    df = pd.read_csv(path)
    df["date"] = pd.to_datetime(df["date"])
    for c in ID_COLS:
        df[c] = df[c].astype(str)
    return df


def dataset_is_synthetic(cfg: dict, tables: dict | None = None) -> bool:
    if cfg["dataset"].get("is_synthetic"):
        return True
    if tables and tables.get("sales") is not None and "is_synthetic" in tables["sales"].columns:
        return bool(tables["sales"]["is_synthetic"].max() == 1)
    return False
