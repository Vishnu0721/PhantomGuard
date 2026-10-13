from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from src.config import Paths, resolve
from src.pipeline import run
from src.utils import read_json

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def run_meta(tiny_cfg):
    return run(tiny_cfg["_path"])


def test_pipeline_outputs(tiny_cfg, run_meta):
    paths = Paths.from_config(tiny_cfg)
    assert paths.scored_panel.exists()
    assert (paths.processed / "alerts.parquet").exists()
    assert (paths.reports / "evaluation.md").exists()
    assert run_meta["synthetic"] is True
    assert run_meta["primary_detector"] in run_meta["detectors"]
    md = (paths.reports / "evaluation.md").read_text(encoding="utf-8")
    assert "SYNTHETIC BENCHMARK" in md


def test_export_matches_configured_format(tiny_cfg, run_meta):
    paths = Paths.from_config(tiny_cfg)
    out = pd.read_csv(paths.root / tiny_cfg["export"]["path"])
    assert list(out.columns) == list(tiny_cfg["export"]["columns"].keys())
    assert out.groupby(["date", "store_id"]).size().max() <= tiny_cfg["ranking"]["top_k"]
    assert not out.duplicated(["date", "store_id", "sku_id"]).any()
    test_end = pd.Timestamp(tiny_cfg["splits"]["test_end"])
    val_end = pd.Timestamp(tiny_cfg["splits"]["val_end"])
    d = pd.to_datetime(out["date"])
    assert d.min() > val_end and d.max() <= test_end


def test_alerts_have_reasons_and_revenue(tiny_cfg, run_meta):
    a = pd.read_parquet(Paths.from_config(tiny_cfg).processed / "alerts.parquet")
    assert a["reasons"].str.contains("ZERO_STREAK").all()
    assert (a["recoverable_next_h"] >= 0).all()
    assert a["possible_cause_code"].notna().all()
    assert (a["is_synthetic"] == 1).all()


def test_official_files_untouched(tiny_cfg, run_meta):
    base = resolve(tiny_cfg["dataset"]["base_dir"])
    info = read_json(base / "DATASET_INFO.json")
    assert len(pd.read_csv(base / "inventory.csv")) == info["rows_inventory"]


def test_official_evaluator_if_present(tiny_cfg, run_meta):
    evaluator = ROOT / tiny_cfg["evaluation"]["official_evaluator_path"]
    if not evaluator.exists():
        pytest.skip("Official evaluate.py not supplied; comparison test skipped.")
    import subprocess
    import sys
    preds = Paths.from_config(tiny_cfg).root / tiny_cfg["export"]["path"]
    args = [a.replace("{predictions}", str(preds)) for a in tiny_cfg["evaluation"]["official_evaluator_args"]]
    proc = subprocess.run([sys.executable, str(evaluator)] + args, capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
