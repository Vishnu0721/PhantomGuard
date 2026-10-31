"""Load the supplied files and map their columns to canonical names defined in the config.

Hidden evaluation labels are intentionally NOT loadable from here; see src/evaluation.py.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from .config import data_path, label_path, resolve
from .utils import get_logger

log = get_logger()

REQUIRED = {
    "sales": ["date", "store_id", "sku_id", "units_sold"],
    "inventory": ["date", "store_id", "sku_id", "on_hand"],
}
DATE_COLS = {"date", "start_date", "end_date"}
ID_COLS = {"store_id", "sku_id"}
_READ_CACHE: dict[str, pd.DataFrame] = {}


class DataFileError(Exception):
    pass


def _read(path: Path, use_cache: bool = True) -> pd.DataFrame:
    key = str(path.resolve())
    if use_cache and key in _READ_CACHE:
        return _READ_CACHE[key]
    if path.suffix.lower() == ".parquet":
        df = pd.read_parquet(path)
    else:
        df = pd.read_csv(path, low_memory=False)
    if use_cache:
        _READ_CACHE[key] = df
    return df


def clear_read_cache() -> None:
    _READ_CACHE.clear()


def _apply_mapping(raw: pd.DataFrame, mapping: dict, required_canons: list[str], path: Path) -> pd.DataFrame:
    missing = [canon for canon, src in mapping.items() if src not in raw.columns and canon in required_canons]
    if missing:
        raise DataFileError(f"{path.name}: missing required columns {missing} (config maps {mapping})")
    rename = {src: canon for canon, src in mapping.items() if src in raw.columns}
    df = raw.rename(columns=rename)
    keep = [c for c in mapping if c in df.columns]
    extras = [c for c in ("is_synthetic", "on_promo") if c in df.columns and c not in keep]
    df = df[keep + extras].copy()
    for c in ID_COLS & set(df.columns):
        df[c] = df[c].astype(str).str.strip()
    for c in DATE_COLS & set(df.columns):
        df[c] = pd.to_datetime(df[c], errors="coerce")
    df.attrs["source_path"] = str(path)
    df.attrs["raw_columns"] = list(raw.columns)
    return df


def load_table(cfg: dict, key: str, required: bool = False) -> pd.DataFrame | None:
    spec = cfg["dataset"]["files"].get(key) or {}
    path = data_path(cfg, key)
    if path is None or not path.exists():
        if required:
            raise DataFileError(f"Required file for '{key}' not found: {path}")
        log.info("Optional table '%s' not supplied (%s)", key, path)
        return None
    raw = _read(path)
    return _apply_mapping(raw, spec.get("columns", {}), REQUIRED.get(key, []), path)


def _panel_path(cfg: dict) -> Path | None:
    spec = cfg["dataset"]["files"].get("panel") or {}
    rel = spec.get("path")
    if not rel:
        return None
    return resolve(Path(cfg["dataset"]["base_dir"]) / rel)


def _load_sales_inventory_from_panel(cfg: dict) -> tuple[pd.DataFrame, pd.DataFrame]:
    """One parquet read → aligned sales + inventory frames (same row order)."""
    path = _panel_path(cfg)
    if path is None or not path.exists():
        raise DataFileError(f"Panel file not found: {path}")
    raw = _read(path)
    panel_map = (cfg["dataset"]["files"].get("panel") or {}).get("columns") or {}
    sales_map = cfg["dataset"]["files"]["sales"].get("columns", {})
    inv_map = cfg["dataset"]["files"]["inventory"].get("columns", {})
    # Prefer the panel block; fall back to sales/inventory maps for the same file.
    mapping = {**sales_map, **inv_map, **panel_map}
    required = sorted(set(REQUIRED["sales"] + REQUIRED["inventory"]))
    mapped = _apply_mapping(raw, mapping, required, path)
    sales_cols = [
        c for c in ("date", "store_id", "sku_id", "units_sold", "on_promo", "is_synthetic") if c in mapped.columns
    ]
    inv_cols = [c for c in ("date", "store_id", "sku_id", "on_hand") if c in mapped.columns]
    sales = mapped[sales_cols].copy()
    inventory = mapped[inv_cols].copy()
    sales.attrs["source_path"] = str(path)
    sales.attrs["raw_columns"] = list(raw.columns)
    inventory.attrs["source_path"] = str(path)
    inventory.attrs["raw_columns"] = list(raw.columns)
    return sales, inventory


def _pipe_values(value) -> list[str]:
    if value is None or (isinstance(value, float) and np.isnan(value)):
        return []
    text = str(value).strip()
    if not text or text.lower() in {"nan", "none", "null"}:
        return []
    return [p.strip() for p in text.split("|") if p.strip()]


def _normalize_discount_pct(series: pd.Series) -> pd.Series:
    """Official calendars use percent (e.g. 50); synthetic uses fractions (0.5)."""
    s = pd.to_numeric(series, errors="coerce")
    if s.notna().any() and float(s.max()) > 1.0:
        return s / 100.0
    return s


def expand_official_promo_calendar(
    promos: pd.DataFrame, stores: pd.DataFrame | None, products: pd.DataFrame | None
) -> pd.DataFrame:
    """Expand TalentAP promotion_calendar rows to sku_id × store_id intervals."""
    cols = ["sku_id", "store_id", "start_date", "end_date", "discount_pct"]
    if promos is None or promos.empty:
        return pd.DataFrame(columns=cols)
    if stores is None or stores.empty or products is None or products.empty:
        log.warning("official_calendar promotions need stores + products; leaving promotions empty")
        return pd.DataFrame(columns=cols)

    stores = stores.copy()
    products = products.copy()
    for c in ("store_id", "format", "region", "state"):
        if c in stores.columns:
            stores[c] = stores[c].astype(str)
    for c in ("sku_id", "category", "subcategory"):
        if c in products.columns:
            products[c] = products[c].astype(str)

    skus_by_cat = (
        products.groupby("category", observed=True)["sku_id"].apply(list).to_dict()
        if "category" in products.columns
        else {}
    )
    skus_by_sub = (
        products.groupby("subcategory", observed=True)["sku_id"].apply(list).to_dict()
        if "subcategory" in products.columns
        else {}
    )
    all_skus = products["sku_id"].tolist()
    all_stores = stores["store_id"].tolist()
    stores_by_format = (
        stores.groupby("format", observed=True)["store_id"].apply(list).to_dict() if "format" in stores.columns else {}
    )
    stores_by_region = (
        stores.groupby("region", observed=True)["store_id"].apply(list).to_dict() if "region" in stores.columns else {}
    )
    stores_by_state = (
        stores.groupby("state", observed=True)["store_id"].apply(list).to_dict() if "state" in stores.columns else {}
    )

    rows: list[dict] = []
    for r in promos.itertuples(index=False):
        level = str(getattr(r, "scope_level", "sku") or "sku").strip().lower()
        scope_vals = _pipe_values(getattr(r, "scope_value", ""))
        if level == "sku":
            sku_ids = scope_vals or all_skus
        elif level in ("sub_category", "subcategory"):
            sku_ids = [s for v in scope_vals for s in skus_by_sub.get(v, [])]
        elif level == "category":
            sku_ids = [s for v in scope_vals for s in skus_by_cat.get(v, [])]
        else:
            sku_ids = []
        if not sku_ids:
            continue

        store_scope = str(getattr(r, "store_scope", "all") or "all").strip().lower()
        store_vals = _pipe_values(getattr(r, "store_scope_value", ""))
        if store_scope == "all" or not store_vals:
            store_ids = all_stores
        elif store_scope == "format":
            store_ids = [s for v in store_vals for s in stores_by_format.get(v, [])]
        elif store_scope == "region":
            store_ids = [s for v in store_vals for s in stores_by_region.get(v, [])]
        elif store_scope == "state":
            store_ids = [s for v in store_vals for s in stores_by_state.get(v, [])]
        else:
            store_ids = all_stores
        if not store_ids:
            continue

        disc = pd.to_numeric(getattr(r, "discount_pct", np.nan), errors="coerce")
        if pd.notna(disc) and float(disc) > 1.0:
            disc = float(disc) / 100.0
        start = pd.Timestamp(r.start_date)
        end = pd.Timestamp(r.end_date)
        if pd.isna(start) or pd.isna(end) or end < start:
            continue
        for sku in sku_ids:
            for store in store_ids:
                rows.append(
                    {
                        "sku_id": sku,
                        "store_id": store,
                        "start_date": start,
                        "end_date": end,
                        "discount_pct": float(disc) if pd.notna(disc) else np.nan,
                    }
                )

    out = pd.DataFrame(rows, columns=cols)
    if len(out):
        out = out.drop_duplicates(["sku_id", "store_id", "start_date", "end_date"], keep="first")
    log.info("Expanded official promotion calendar to %d sku-store intervals", len(out))
    return out


def _finalize_promotions(
    promos: pd.DataFrame | None, cfg: dict, stores: pd.DataFrame | None, products: pd.DataFrame | None
) -> pd.DataFrame | None:
    if promos is None:
        return None
    spec = cfg["dataset"]["files"].get("promotions") or {}
    fmt = (spec.get("format") or "intervals").lower()
    if fmt == "official_calendar":
        out = expand_official_promo_calendar(promos, stores, products)
    else:
        out = promos.copy()
        if "discount_pct" in out.columns:
            out["discount_pct"] = _normalize_discount_pct(out["discount_pct"])
    out.attrs["source_path"] = promos.attrs.get("source_path", "")
    out.attrs["raw_columns"] = promos.attrs.get("raw_columns", list(promos.columns))
    return out


def load_all(cfg: dict) -> dict[str, pd.DataFrame | None]:
    clear_read_cache()
    panel_path = _panel_path(cfg)
    if panel_path is not None and panel_path.exists():
        sales, inventory = _load_sales_inventory_from_panel(cfg)
        tables: dict[str, pd.DataFrame | None] = {
            "sales": sales,
            "inventory": inventory,
            "_complete_panel": True,  # type: ignore[dict-item]
        }
    else:
        tables = {
            "sales": load_table(cfg, "sales", required=True),
            "inventory": load_table(cfg, "inventory", required=True),
        }

    for key in ("holidays", "stores", "products"):
        tables[key] = load_table(cfg, key)

    # Complete official panel already has on_promo; skip calendar→interval explosion (RAM).
    if cfg["dataset"].get("complete_daily_panel") and "on_promo" in (
        tables["sales"].columns if tables["sales"] is not None else []
    ):
        tables["promotions"] = None
        log.info("Skipping promotion calendar expansion; using on_promo from the complete panel")
    else:
        tables["promotions"] = load_table(cfg, "promotions")
        tables["promotions"] = _finalize_promotions(
            tables.get("promotions"), cfg, tables.get("stores"), tables.get("products")
        )

    for name, df in tables.items():
        if name.startswith("_") or df is None:
            continue
        src = Path(str(df.attrs.get("source_path", "?"))).name
        log.info("Loaded %-10s %9d rows from %s", name, len(df), src)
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
        if c in df.columns:
            df[c] = df[c].astype(str)
    # Official truth uses label_type; only phantom/misplaced count as positives.
    if "label_type" in df.columns:
        df = df[df["label_type"].astype(str).isin(["phantom", "misplaced"])].copy()
    elif "counts_as_positive" in df.columns:
        df = df[df["counts_as_positive"].astype(str).str.lower().isin(["true", "1"])].copy()
    return df


def dataset_is_synthetic(cfg: dict, tables: dict | None = None) -> bool:
    if cfg["dataset"].get("is_synthetic"):
        return True
    if tables and tables.get("sales") is not None and "is_synthetic" in tables["sales"].columns:
        return bool(tables["sales"]["is_synthetic"].max() == 1)
    return False
