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
    assert a["reasons"].str.contains("ZERO_STREAK|STORE_CLOSED_PAD", regex=True).all()
    assert (a["recoverable_next_h"] >= 0).all()
    assert a["possible_cause_code"].notna().all()
    assert (a["is_synthetic"] == 1).all()


def test_official_files_untouched(tiny_cfg, run_meta):
    base = resolve(tiny_cfg["dataset"]["base_dir"])
    info = read_json(base / "DATASET_INFO.json")
    assert len(pd.read_csv(base / "inventory.csv")) == info["rows_inventory"]


def test_official_evaluator_if_present(tiny_cfg, run_meta, tmp_path):
    """Smoke the official TalentAP evaluate.py CLI (unchanged) on a compatible truth file."""
    evaluator = ROOT / tiny_cfg["evaluation"]["official_evaluator_path"]
    if not evaluator.exists():
        pytest.skip("Official evaluate.py not supplied; comparison test skipped.")
    import subprocess
    import sys

    paths = Paths.from_config(tiny_cfg)
    preds = paths.root / tiny_cfg["export"]["path"]
    assert preds.exists()
    # Tiny synthetic labels use is_phantom; evaluate.py expects label_type + episode_id.
    base = resolve(tiny_cfg["dataset"]["base_dir"])
    raw = pd.read_csv(base / "labels" / "ground_truth_SYNTHETIC.csv")
    if "is_phantom" in raw.columns:
        pos = raw[raw["is_phantom"].astype(int) == 1].copy()
    elif "label_type" in raw.columns:
        pos = raw[raw["label_type"].astype(str).isin(["phantom", "misplaced"])].copy()
    else:
        pos = raw
    if pos.empty:
        pytest.skip("No synthetic positives to map into TalentAP truth format.")
    truth = pos[["date", "store_id", "sku_id"]].drop_duplicates().copy()
    truth["date"] = pd.to_datetime(truth["date"]).dt.strftime("%Y-%m-%d")
    truth["label_type"] = "phantom"
    truth["episode_id"] = [f"EP-TEST-{i}" for i in range(len(truth))]
    truth_path = tmp_path / "talentap_shaped_truth.csv"
    truth.to_csv(truth_path, index=False)
    # Official evaluate.py wants confidence in [0, 1]. Tiny synthetic export stores risk_score 0-100.
    sub = pd.read_csv(preds)
    if "confidence" in sub.columns:
        conf = pd.to_numeric(sub["confidence"], errors="coerce")
    elif "score" in sub.columns:
        conf = pd.to_numeric(sub["score"], errors="coerce")
    else:
        conf = pd.Series(0.5, index=sub.index)
    # risk_score / legacy score are 0-100 ranks; scale only when values look like that
    if conf.notna().any() and float(conf.max()) > 1.0:
        conf = conf / 100.0
    sub["confidence"] = conf.clip(0, 1).fillna(0.0)
    if "reason" not in sub.columns:
        sub["reason"] = sub["reasons"] if "reasons" in sub.columns else "test"
    sub_path = tmp_path / "submission.csv"
    sub[["date", "store_id", "sku_id", "rank", "confidence", "reason"]].to_csv(sub_path, index=False)
    out_json = tmp_path / "score.json"
    proc = subprocess.run(
        [
            sys.executable,
            str(evaluator),
            "--submission",
            str(sub_path),
            "--truth",
            str(truth_path),
            "--out",
            str(out_json),
        ],
        capture_output=True,
        text=True,
        cwd=str(ROOT),
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert out_json.exists()
