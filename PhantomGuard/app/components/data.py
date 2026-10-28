"""Cached data access for the dashboard. Reads pipeline outputs only (never hidden labels)."""
from __future__ import annotations

import sys
from pathlib import Path

import duckdb
import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.audit_service import AuditStore  # noqa: E402
from src.config import Paths, load_config, resolve  # noqa: E402
from src.utils import read_json  # noqa: E402


@st.cache_resource
def get_config() -> dict:
    return load_config()


def get_paths() -> Paths:
    return Paths.from_config(get_config())


@st.cache_resource
def get_audit_store() -> AuditStore:
    return AuditStore(resolve(get_config()["app"]["audit_db"]))


def _mtime(path: Path) -> float:
    return path.stat().st_mtime if path.exists() else 0.0


@st.cache_data(show_spinner=False)
def _load_meta(path: str, mtime: float) -> dict:
    return read_json(Path(path), default={}) or {}


def load_meta() -> dict:
    p = get_paths().metadata
    return _load_meta(str(p), _mtime(p))


@st.cache_data(show_spinner="Loading alerts...")
def _load_alerts(path: str, mtime: float) -> pd.DataFrame:
    df = pd.read_parquet(path)
    df["date"] = pd.to_datetime(df["date"])
    for c in ("store_id", "sku_id", "product_name", "category", "velocity_band", "store_name", "city", "state",
              "format", "brand", "subcategory", "pack_size", "possible_cause_label"):
        if c in df.columns:
            df[c] = df[c].astype(str).replace({"nan": ""})
    return df


def load_alerts() -> pd.DataFrame:
    p = get_paths().processed / "alerts.parquet"
    if not p.exists():
        return pd.DataFrame()
    return _load_alerts(str(p), _mtime(p))


@st.cache_data(show_spinner=False)
def _load_supply(path: str, mtime: float) -> pd.DataFrame:
    df = pd.read_parquet(path)
    if "date" in df.columns:
        df["date"] = pd.to_datetime(df["date"])
    for c in ("sku_id", "product_name", "category"):
        if c in df.columns:
            df[c] = df[c].astype(str).replace({"nan": ""})
    return df


def load_supply() -> pd.DataFrame:
    """Chain-wide items kept off the shelf-check list. Empty until a pipeline writes the file."""
    p = get_paths().processed / "supply_alerts.parquet"
    if not p.exists():
        return pd.DataFrame()
    return _load_supply(str(p), _mtime(p))


def pipeline_ready() -> bool:
    paths = get_paths()
    return paths.metadata.exists() and (paths.processed / "alerts.parquet").exists() and paths.scored_panel.exists()


@st.cache_data(show_spinner=False)
def _series(path: str, mtime: float, store_id: str, sku_id: str) -> pd.DataFrame:
    q = f"SELECT * FROM read_parquet('{path}') WHERE CAST(store_id AS VARCHAR) = ? AND CAST(sku_id AS VARCHAR) = ? ORDER BY date"
    df = duckdb.execute(q, [store_id, sku_id]).df()
    df["date"] = pd.to_datetime(df["date"])
    return df


def load_series(store_id: str, sku_id: str) -> pd.DataFrame:
    p = get_paths().scored_panel
    return _series(str(p).replace("\\", "/"), _mtime(p), str(store_id), str(sku_id))


@st.cache_data(show_spinner=False)
def _peers(path: str, mtime: float, sku_id: str) -> pd.DataFrame:
    q = (f"SELECT date, CAST(store_id AS VARCHAR) AS store_id, units_sold, expected_units FROM read_parquet('{path}') "
         f"WHERE CAST(sku_id AS VARCHAR) = ? ORDER BY date")
    df = duckdb.execute(q, [sku_id]).df()
    df["date"] = pd.to_datetime(df["date"])
    return df


def load_peers(sku_id: str) -> pd.DataFrame:
    p = get_paths().scored_panel
    return _peers(str(p).replace("\\", "/"), _mtime(p), str(sku_id))


@st.cache_data(show_spinner=False)
def _sku_index(path: str, mtime: float) -> pd.DataFrame:
    cols = set(duckdb.execute(f"SELECT * FROM read_parquet('{path}') LIMIT 0").df().columns)
    opt = [c for c in ("store_name", "city", "state", "brand", "pack_size") if c in cols]
    extra = "".join(f", CAST({c} AS VARCHAR) AS {c}" for c in opt)
    q = (f"SELECT DISTINCT CAST(store_id AS VARCHAR) AS store_id, CAST(sku_id AS VARCHAR) AS sku_id, "
         f"CAST(product_name AS VARCHAR) AS product_name, CAST(category AS VARCHAR) AS category{extra} "
         f"FROM read_parquet('{path}') ORDER BY store_id, sku_id")
    return duckdb.execute(q).df()


@st.cache_data(show_spinner=False)
def load_store_master() -> pd.DataFrame:
    """Store master with city and state when the dataset supplies them."""
    from src.data_loader import load_table
    try:
        df = load_table(get_config(), "stores")
    except Exception:
        return pd.DataFrame()
    if df is None or df.empty:
        return pd.DataFrame()
    df = df.copy()
    df["store_id"] = df["store_id"].astype(str)
    for c in ("store_name", "city", "state", "format"):
        if c in df.columns:
            df[c] = df[c].astype(str).replace({"nan": ""})
    return df.drop_duplicates("store_id")


@st.cache_data(show_spinner=False)
def product_master() -> pd.DataFrame:
    """Item master as supplied (barcode, MRP, ...) - empty when the dataset has no products file."""
    from src.data_loader import load_table
    try:
        df = load_table(get_config(), "products")
    except Exception:
        return pd.DataFrame()
    if df is None:
        return pd.DataFrame()
    df["sku_id"] = df["sku_id"].astype(str)
    return df.drop_duplicates("sku_id").set_index("sku_id")


def sku_index() -> pd.DataFrame:
    p = get_paths().scored_panel
    return _sku_index(str(p).replace("\\", "/"), _mtime(p))


def load_report_csv(name: str) -> pd.DataFrame:
    p = get_paths().reports / name
    if not p.exists():
        return pd.DataFrame()
    df = pd.read_csv(p)
    if "date" in df.columns:
        df["date"] = pd.to_datetime(df["date"])
    return df
