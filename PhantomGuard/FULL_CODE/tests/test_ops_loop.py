"""Phase A — close-the-loop helpers (no Streamlit / no panel I/O)."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pandas as pd
import pytest

from src.ops_loop import (
    alert_key,
    alert_keys_frame,
    data_freshness,
    loop_step_states,
)


def test_alert_key_stable_format():
    assert alert_key("2026-09-30", "STR-1", "SKU-A") == "2026-09-30|STR-1|SKU-A"
    assert alert_key(pd.Timestamp("2026-09-30"), "STR-1", "SKU-A") == "2026-09-30|STR-1|SKU-A"


def test_alert_keys_frame():
    df = pd.DataFrame(
        {
            "date": ["2026-09-01", "2026-09-02"],
            "store_id": ["S1", "S2"],
            "sku_id": ["K1", "K2"],
        }
    )
    keys = alert_keys_frame(df)
    assert list(keys) == ["2026-09-01|S1|K1", "2026-09-02|S2|K2"]
    assert alert_keys_frame(pd.DataFrame()).empty


def test_loop_highlights_current_and_keeps_verify_upcoming():
    steps = loop_step_states("detect")
    assert [s["code"] for s in steps] == ["detect", "investigate", "record", "action", "verify"]
    assert steps[0]["active"] is True
    assert steps[-1]["upcoming"] is True
    multi = loop_step_states(("record", "action"))
    assert multi[2]["active"] and multi[3]["active"]
    assert multi[-1]["upcoming"] is True


def test_loop_rejects_unknown_step():
    with pytest.raises(ValueError):
        loop_step_states("not_a_step")


def test_data_freshness_uses_real_mtime(tmp_path: Path):
    panel = tmp_path / "scored_panel.parquet"
    panel.write_bytes(b"x")
    info = data_freshness(
        business_date="2026-09-30",
        panel_path=panel,
        alerts_path=None,
        now=datetime(2026, 9, 30, 12, 0, 0),
    )
    assert info["business_date"] == "2026-09-30"
    assert "2026-09-30" in info["chip_business"] or "30 Sep" in info["chip_business"]
    assert info["panel_mtime"] is not None
    assert "Panel file" in info["chip_panel"]
    assert "Business 2026-09-30" in info["summary"]


def test_eval_freshness_is_file_age_not_drift(tmp_path: Path):
    from src.ops_loop import eval_freshness

    panel = tmp_path / "scored_panel.parquet"
    score = tmp_path / "official_score_dev.json"
    panel.write_bytes(b"p")
    score.write_text("{}", encoding="utf-8")
    info = eval_freshness(
        panel_path=panel,
        score_path=score,
        score_source="live",
        now=datetime(2026, 10, 1, 12, 0, 0),
    )
    assert "Scored panel" in info["chip_panel"]
    assert "live" in info["chip_score"]
    assert "drift" in info["note"].lower()
    assert info["panel_mtime"] is not None
    assert info["score_mtime"] is not None
