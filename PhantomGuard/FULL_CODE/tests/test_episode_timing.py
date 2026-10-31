"""Phase 3 episode timing / time-slice helpers (local, no official evaluate.py)."""

from __future__ import annotations

import pandas as pd

from src.evaluation import episode_timing_breakdown, time_window_precision_slices


def test_episode_timing_early_late_missed():
    # Episode A: days 1–3, flagged on day 1 (delay 0) → early
    # Episode B: days 1–5, flagged on day 4 (delay 3) → late
    # Episode C: days 1–2, never flagged → missed
    truth = pd.DataFrame(
        {
            "date": pd.to_datetime(
                [
                    "2026-07-01",
                    "2026-07-02",
                    "2026-07-03",
                    "2026-07-01",
                    "2026-07-02",
                    "2026-07-03",
                    "2026-07-04",
                    "2026-07-05",
                    "2026-07-01",
                    "2026-07-02",
                ]
            ),
            "store_id": ["S"] * 10,
            "sku_id": ["A", "A", "A", "B", "B", "B", "B", "B", "C", "C"],
        }
    )
    alerts = pd.DataFrame(
        {
            "date": pd.to_datetime(["2026-07-01", "2026-07-04"]),
            "store_id": ["S", "S"],
            "sku_id": ["A", "B"],
            "rank": [1, 1],
            "score": [1.0, 1.0],
        }
    )
    d = episode_timing_breakdown(alerts, truth, early_max_delay_days=1)
    assert d["available"]
    assert d["n_episodes"] == 3
    assert d["n_detected"] == 2
    assert d["n_missed"] == 1
    assert d["share_early_of_all"] == 1 / 3
    assert d["share_late_of_all"] == 1 / 3
    assert d["share_missed_of_all"] == 1 / 3


def test_time_slices_three_buckets():
    dates = pd.date_range("2026-06-01", periods=90, freq="D")
    truth = pd.DataFrame(
        {
            "date": dates,
            "store_id": "S",
            "sku_id": "K",
        }
    )
    # Flag every day so local P@K is defined
    alerts = truth.assign(rank=1, score=1.0)
    ts = time_window_precision_slices(alerts, truth, k=20, n_slices=3)
    assert ts["available"]
    assert len(ts["slices"]) == 3
    assert all(s.get("alerts", 0) > 0 for s in ts["slices"])
