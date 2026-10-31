"""Phase 3 — holdout, backups, signed export, error budget, ops API smoke."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from src.app_db import backend_kind, backup_sqlite
from src.holdout import ARM_CONTROL, ARM_EXCLUDED, ARM_TREATMENT, holdout_summary, tag_holdout_arms
from src.ops_monitor import build_health_snapshot, error_budget
from src.quarantine import LANE_ACTIONABLE, LANE_QUARANTINE, tag_alert_lanes
from src.signed_export import verify_manifest, write_signed_pack


def test_holdout_excludes_urgent_and_is_stable():
    df = pd.DataFrame(
        [
            {"store_id": "S1", "sku_id": "A", "alert_rank": 1},
            {"store_id": "S1", "sku_id": "B", "alert_rank": 12},
            {"store_id": "S1", "sku_id": "C", "alert_rank": 15},
        ]
    )
    a = tag_holdout_arms(df, holdout_share=0.5, urgent_rank_max=5)
    b = tag_holdout_arms(df, holdout_share=0.5, urgent_rank_max=5)
    assert a.loc[0, "holdout_arm"] == ARM_EXCLUDED
    assert list(a["holdout_arm"]) == list(b["holdout_arm"])
    assert set(a.loc[1:, "holdout_arm"]).issubset({ARM_TREATMENT, ARM_CONTROL})
    summ = holdout_summary(a)
    assert summ["excluded"] == 1


def test_holdout_confirmed_keys_excluded():
    df = pd.DataFrame([{"store_id": "S1", "sku_id": "Z", "alert_rank": 20}])
    out = tag_holdout_arms(df, confirmed_keys={("S1", "Z")}, holdout_share=0.5)
    assert out.iloc[0]["holdout_arm"] == ARM_EXCLUDED


def test_sqlite_backup_and_retention(tmp_path: Path):
    db = tmp_path / "audit.db"
    import sqlite3

    with sqlite3.connect(db) as con:
        con.execute("CREATE TABLE t (id INTEGER)")
        con.commit()
    backup_dir = tmp_path / "backups"
    r1 = backup_sqlite(db, backup_dir=backup_dir, keep=2)
    backup_sqlite(db, backup_dir=backup_dir, keep=2)
    r3 = backup_sqlite(db, backup_dir=backup_dir, keep=2)
    assert r1["ok"] and r3["ok"]
    assert len(list(backup_dir.glob("audit_*.db"))) <= 2
    assert backend_kind({}) == "sqlite"


def test_signed_export_roundtrip(tmp_path: Path):
    root = tmp_path / "root"
    root.mkdir()
    f = root / "a.txt"
    f.write_text("hello", encoding="utf-8")
    out = tmp_path / "pack"
    manifest = write_signed_pack(out_dir=out, root=root, files=[f], model_version="test")
    assert manifest.exists()
    data = json.loads(manifest.read_text(encoding="utf-8"))
    assert data["file_count"] == 1
    assert data["files"][0]["sha256"]
    ok = verify_manifest(manifest, root=root)
    assert ok["ok"]
    f.write_text("tampered", encoding="utf-8")
    bad = verify_manifest(manifest, root=root)
    assert not bad["ok"] and bad["mismatches"]


def test_error_budget_burns_on_stale():
    b = error_budget(
        stale=True,
        missing_alerts=False,
        case_sync_ok=True,
        sla_overdue=0,
        sla_open=10,
    )
    assert not b["ok"] and "stale_scores" in b["burns"]
    health = build_health_snapshot(
        alerts_path=Path("does-not-exist.parquet"),
        panel_path=None,
        sla_hours=24,
    )
    assert health["stale"] and not health["ok"]


def test_quarantine_vectorized_matches_helper():
    df = pd.DataFrame(
        [
            {"store_id": "S1", "sku_id": "A", "caveats": "PEERS_ALSO_LOW: x", "reasons": "ZERO"},
            {"store_id": "S1", "sku_id": "B", "caveats": "", "reasons": "ZERO_STREAK"},
            {"store_id": "S1", "sku_id": "C", "list_tier": "closure_pad", "caveats": "", "reasons": ""},
            {"store_id": "S1", "sku_id": "D", "caveats": "", "reasons": "", "sales_observed": False},
        ]
    )
    out = tag_alert_lanes(df)
    assert out.loc[0, "lane"] == LANE_QUARANTINE
    assert out.loc[1, "lane"] == LANE_ACTIONABLE
    assert out.loc[2, "lane"] == LANE_QUARANTINE
    assert out.loc[3, "lane"] == LANE_QUARANTINE
