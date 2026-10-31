"""Phase 5 — Measurement for CSPI + Adaptive (trust / ops proof).

Read-only analytics. Never rewrites Top-20 or official_score_dev.
"""

from __future__ import annotations

from typing import Any

import pandas as pd

from .adaptive_inspection import (
    REC_DEFER,
    REC_INSPECT_NOW,
    REC_SUPPRESS_REPEAT,
    attach_recommendations,
)
from .cspi import build_cspi_candidates
from .ranking import CHAIN_PEER_MAX
from .utils import read_json


def _quiet_sku_days(supply: pd.DataFrame, *, day: pd.Timestamp, min_stores: int, max_peer: float) -> int:
    """SKU-days that look multi-store quiet (denominator for CSPI coverage)."""
    if supply is None or supply.empty:
        return 0
    s = supply.copy()
    s["date"] = pd.to_datetime(s["date"])
    s = s[s["date"] == pd.Timestamp(day).normalize()]
    if s.empty:
        return 0
    peer = pd.to_numeric(s["peer_ratio_7"], errors="coerce")
    n = pd.to_numeric(s["n_stores"], errors="coerce")
    return int(((n >= 2) & peer.notna() & (peer < float(max_peer))).sum())


def measure_innovation_day(
    *,
    day: pd.Timestamp | str,
    alerts: pd.DataFrame,
    supply: pd.DataFrame,
    audits: pd.DataFrame | None = None,
    cfg: dict | None = None,
    official_p20: float | None = None,
) -> dict[str, Any]:
    day = pd.Timestamp(day).normalize()
    innov = (cfg or {}).get("innovations") or {}
    cspi_cfg = innov.get("cspi") or {}
    ad = innov.get("adaptive_inspection") or {}
    min_stores = int(cspi_cfg.get("min_stores", 3))
    max_peer = float(cspi_cfg.get("max_peer_ratio", CHAIN_PEER_MAX))

    today = alerts[pd.to_datetime(alerts["date"]) == day].copy() if len(alerts) else pd.DataFrame()
    if len(today):
        today = attach_recommendations(
            today,
            audits=audits,
            as_of=day,
            count_now_ranks=int(ad.get("count_now_ranks", 5)),
            suppress_min_checks=int(ad.get("suppress_min_checks", 3)),
            suppress_window_days=int(ad.get("suppress_window_days", 14)),
            high_value_rupees=float(ad.get("high_value_rupees", 2000)),
        )

    cspi = build_cspi_candidates(supply, day=day, min_stores=min_stores, max_peer_ratio=max_peer)
    quiet_all = _quiet_sku_days(supply, day=day, min_stores=2, max_peer=max_peer)
    coverage = (float(len(cspi)) / float(quiet_all)) if quiet_all else None

    rec_counts = {}
    if len(today) and "recommendation" in today.columns:
        rec_counts = {str(k): int(v) for k, v in today["recommendation"].value_counts().items()}

    n_inspect = int(rec_counts.get(REC_INSPECT_NOW, 0))
    n_defer = int(rec_counts.get(REC_DEFER, 0))
    n_suppress = int(rec_counts.get(REC_SUPPRESS_REPEAT, 0))
    n_alerts = int(len(today))

    # Suppress quality: among SUPPRESS_REPEAT SKUs, share with a later confirmed-like audit
    suppress_quality: dict[str, Any] = {"available": False}
    if n_suppress and audits is not None and len(audits) and len(today):
        sub = today[today["recommendation"] == REC_SUPPRESS_REPEAT][["store_id", "sku_id"]].drop_duplicates()
        a = audits.copy()
        a["store_id"] = a["store_id"].astype(str)
        a["sku_id"] = a["sku_id"].astype(str)
        if "alert_date" in a.columns:
            a["_d"] = pd.to_datetime(a["alert_date"], errors="coerce")
            later = a[a["_d"] > day]
        else:
            later = a.iloc[0:0]
        keys = set(zip(sub["store_id"].astype(str), sub["sku_id"].astype(str), strict=False))
        hit = 0
        if len(later) and "outcome" in later.columns:
            for (s, k), g in later.groupby(["store_id", "sku_id"]):
                if (str(s), str(k)) not in keys:
                    continue
                oc = g["outcome"].astype(str).str.lower()
                if oc.str.contains("missing|empty|phantom|shrink|not found|shortage", regex=True).any():
                    hit += 1
        suppress_quality = {
            "available": True,
            "n_suppress_keys": int(len(sub)),
            "n_later_confirmed_like": int(hit),
            "later_confirm_rate": round(hit / len(sub), 4) if len(sub) else None,
            "note": "Heuristic on audit outcome text — not official evaluate.py.",
        }

    return {
        "day": day.strftime("%Y-%m-%d"),
        "official_p20_locked": official_p20,
        "cspi": {
            "n_cases": int(len(cspi)),
            "n_multi_store_quiet_sku_days": int(quiet_all),
            "coverage_of_multi_store_quiet": None if coverage is None else round(coverage, 4),
            "min_stores_gate": min_stores,
        },
        "adaptive": {
            "n_alerts": n_alerts,
            "n_inspect_now": n_inspect,
            "n_defer": n_defer,
            "n_suppress_repeat": n_suppress,
            "inspect_now_share": round(n_inspect / n_alerts, 4) if n_alerts else None,
            "recommendation_counts": rec_counts,
        },
        "suppress_quality": suppress_quality,
        "guardrails": {
            "cspi_affects_submission": bool(cspi_cfg.get("affects_submission", False)),
            "adaptive_affects_ranking": bool(ad.get("affects_ranking", False)),
            "note": "Both must stay false while pre70_lock is on.",
        },
    }


def load_locked_p20(reports_dir) -> float | None:
    from pathlib import Path

    p = Path(reports_dir) / "official_score_dev.json"
    blob = read_json(p) if p.exists() else None
    if blob and blob.get("primary_score") is not None:
        return float(blob["primary_score"])
    return None
