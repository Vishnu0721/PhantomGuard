"""models/shipped must never be overwritten by synth/pytest trains."""

from __future__ import annotations

import json
from pathlib import Path

from src.pipeline import SHIPPED_MODELS, ship_models_from_run


def test_ship_models_refuses_pytest_config(tmp_path: Path):
    before = None
    meta_path = SHIPPED_MODELS / "ship_meta.json"
    if meta_path.exists():
        before = meta_path.read_text(encoding="utf-8")

    class _P:
        root = tmp_path / "out"
        models = tmp_path / "models"

    _P.models.mkdir(parents=True)
    (_P.models / "supervised.pkl").write_bytes(b"not-a-real-model")

    ship_models_from_run(
        _P(),
        {"config": str(tmp_path / "tiny.yaml"), "model_version": "should-not-ship"},
    )
    after = meta_path.read_text(encoding="utf-8") if meta_path.exists() else None
    assert before == after
    if after:
        data = json.loads(after)
        assert data.get("model_version") != "should-not-ship"
        assert "should-not-ship" not in after
