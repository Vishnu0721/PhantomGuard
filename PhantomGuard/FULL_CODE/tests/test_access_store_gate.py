"""Phase 4 — empty store allow-list vs Admin all-stores, and filter_stores_frame."""

from __future__ import annotations

import sys
from pathlib import Path
from types import ModuleType

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "app"
if str(APP) not in sys.path:
    sys.path.insert(0, str(APP))

from components import access as access_mod  # noqa: E402

from src.auth import ADMIN, STORE_MANAGER  # noqa: E402


def test_needs_store_assignment(monkeypatch):
    monkeypatch.setattr(access_mod, "get_authorized_store_ids", lambda u: [])
    assert access_mod.needs_store_assignment({"id": "u1", "role": STORE_MANAGER}) is True

    monkeypatch.setattr(access_mod, "get_authorized_store_ids", lambda u: None)
    assert access_mod.needs_store_assignment({"id": "u1", "role": ADMIN}) is False

    monkeypatch.setattr(access_mod, "get_authorized_store_ids", lambda u: ["S1"])
    assert access_mod.needs_store_assignment({"id": "u1", "role": STORE_MANAGER}) is False

    assert access_mod.needs_store_assignment(None) is False


def test_filter_stores_frame_empty_allow_list(monkeypatch):
    df = pd.DataFrame({"store_id": ["S1", "S2"], "sku_id": ["A", "B"]})
    monkeypatch.setattr(access_mod, "get_authorized_store_ids", lambda u: [])
    out = access_mod.filter_stores_frame(df, {"id": "u1"})
    assert out.empty

    monkeypatch.setattr(access_mod, "get_authorized_store_ids", lambda u: None)
    out_all = access_mod.filter_stores_frame(df, {"id": "admin"})
    assert len(out_all) == 2

    monkeypatch.setattr(access_mod, "get_authorized_store_ids", lambda u: ["S2"])
    out_s2 = access_mod.filter_stores_frame(df, {"id": "u1"})
    assert list(out_s2["store_id"]) == ["S2"]


def test_render_no_store_access_gate_stops(monkeypatch):
    """Gate must stop Streamlit when store assignment is missing."""
    stopped = {"n": 0}

    def fake_stop():
        stopped["n"] += 1
        raise SystemExit("st.stop")

    monkeypatch.setattr(access_mod, "needs_store_assignment", lambda u: True)
    monkeypatch.setattr(access_mod.st, "stop", fake_stop)
    monkeypatch.setattr(access_mod.st, "warning", lambda *a, **k: None)
    monkeypatch.setattr(access_mod.st, "info", lambda *a, **k: None)

    fake_ui = ModuleType("components.ui")
    fake_ui.setup_page = lambda *a, **k: None
    monkeypatch.setitem(sys.modules, "components.ui", fake_ui)

    with pytest.raises(SystemExit):
        access_mod.render_no_store_access_gate(
            {"id": "u1", "email": "sm@co.com", "role": STORE_MANAGER},
            page_title="Daily Priority Queue",
        )
    assert stopped["n"] == 1
