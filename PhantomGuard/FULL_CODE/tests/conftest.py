from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.config import load_config  # noqa: E402
from src.synthetic import SyntheticSpec, generate  # noqa: E402


@pytest.fixture(scope="session")
def tiny_cfg(tmp_path_factory) -> dict:
    """A tiny SYNTHETIC dataset (30 SKUs x 3 stores x 1 year) with its own config and output root."""
    tmp = tmp_path_factory.mktemp("pg")
    data_dir = tmp / "data"
    generate(
        SyntheticSpec(n_skus=30, n_stores=3, start="2025-01-01", end="2025-12-31", seed=3), data_dir, verbose=False
    )
    base = yaml.safe_load((ROOT / "configs" / "synthetic.yaml").read_text(encoding="utf-8"))
    base["dataset"]["base_dir"] = str(data_dir)
    base["output_root"] = str(tmp / "out")
    base["splits"] = {"train_end": "2025-08-31", "val_end": "2025-10-31", "test_end": "2025-12-31", "warmup_days": 28}
    base["app"]["audit_db"] = str(tmp / "audit.db")
    base["export"]["path"] = "outputs/submission/predictions.csv"
    # Hard: never let end-to-end tests overwrite models/shipped
    base.setdefault("training", {})["ship_models"] = False
    cfg_path = tmp / "tiny.yaml"
    cfg_path.write_text(yaml.safe_dump(base), encoding="utf-8")
    return load_config(cfg_path)


@pytest.fixture(scope="session")
def tiny_tables(tiny_cfg):
    from src.data_loader import load_all

    return load_all(tiny_cfg)


@pytest.fixture(scope="session")
def tiny_panel(tiny_cfg, tiny_tables) -> pd.DataFrame:
    from src.preprocessing import build_panel

    return build_panel(tiny_tables, tiny_cfg)


@pytest.fixture(scope="session")
def tiny_features(tiny_cfg, tiny_panel):
    from src.anomaly_detection import score_all
    from src.feature_engineering import build_features

    feats, state = build_features(tiny_panel, tiny_cfg)
    score_all(feats)
    return feats, state
