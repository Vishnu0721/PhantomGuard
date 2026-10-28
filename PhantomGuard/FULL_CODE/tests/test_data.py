from __future__ import annotations

import copy

import numpy as np
import pandas as pd
import pytest

from src.data_loader import DataFileError, load_table, load_training_labels
from src.data_validation import validate


def test_loader_maps_columns_and_parses_dates(tiny_tables):
    inv = tiny_tables["inventory"]
    assert {"date", "store_id", "sku_id", "on_hand"} <= set(inv.columns)
    assert "on_hand_eod" not in inv.columns
    assert pd.api.types.is_datetime64_any_dtype(inv["date"])
    assert inv["store_id"].dtype == object


def test_missing_required_file_raises(tiny_cfg):
    cfg = copy.deepcopy(tiny_cfg)
    cfg["dataset"]["files"]["sales"]["path"] = "does_not_exist.csv"
    with pytest.raises(DataFileError):
        load_table(cfg, "sales", required=True)


def test_missing_required_column_raises(tiny_cfg):
    cfg = copy.deepcopy(tiny_cfg)
    cfg["dataset"]["files"]["inventory"]["columns"]["on_hand"] = "not_a_column"
    with pytest.raises(DataFileError):
        load_table(cfg, "inventory", required=True)


def test_validation_detects_injected_quality_issues(tiny_cfg, tiny_tables):
    rep = validate(tiny_tables, tiny_cfg)
    checks = {c["check"]: c["count"] for c in rep["checks"]}
    assert checks["sales: duplicate keys"] > 0
    assert checks["inventory: negative on_hand"] > 0
    assert checks["sales rows missing vs full daily grid"] > 0
    assert rep["status"] == "ok"
    assert rep["summary"]["synthetic"] is True


def test_missing_sales_are_not_zero(tiny_tables, tiny_panel):
    sales = tiny_tables["sales"].drop_duplicates(["date", "store_id", "sku_id"])
    n_grid = len(tiny_panel)
    missing = (~tiny_panel["sales_observed"]).sum()
    assert missing == n_grid - len(sales)
    assert tiny_panel.loc[~tiny_panel["sales_observed"], "units_sold"].isna().all()


def test_negative_inventory_becomes_invalid(tiny_panel):
    assert (tiny_panel["on_hand"].dropna() >= 0).all()
    assert (~tiny_panel["inventory_valid"]).sum() > 0


def test_panel_is_complete_daily_grid(tiny_panel):
    per_series = tiny_panel.groupby("series_id", observed=True)["date"].agg(["size", "min", "max"])
    days = (per_series["max"] - per_series["min"]).dt.days + 1
    assert (per_series["size"] == days).all()
    assert not tiny_panel.duplicated(["store_id", "sku_id", "date"]).any()


def test_training_labels_cannot_point_at_hidden_labels(tiny_cfg):
    cfg = copy.deepcopy(tiny_cfg)
    cfg["dataset"]["labels"]["training_labels_path"] = cfg["dataset"]["labels"]["hidden_eval_path"]
    with pytest.raises(DataFileError):
        load_training_labels(cfg)


def test_generated_files_are_labelled_synthetic(tiny_cfg):
    from src.config import resolve
    base = resolve(tiny_cfg["dataset"]["base_dir"])
    for name in ("sales.csv", "inventory.csv", "products.csv", "labels/ground_truth_SYNTHETIC.csv"):
        df = pd.read_csv(base / name, nrows=50)
        assert (df["is_synthetic"] == 1).all(), name
    assert (base / "DATASET_INFO.json").exists()


def test_phantom_rate_is_realistic(tiny_cfg):
    from src.config import resolve
    import json
    info = json.loads((resolve(tiny_cfg["dataset"]["base_dir"]) / "DATASET_INFO.json").read_text())
    assert 0.005 < info["phantom_row_rate"] < 0.10
