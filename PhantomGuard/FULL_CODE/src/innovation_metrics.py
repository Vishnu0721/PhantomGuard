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
    vru_summary: dict[str, Any] | None = None,
    count_budget_summary: dict[str, Any] | None = None,
    egi_summary: dict[str, Any] | None = None,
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

    vru_cfg = innov.get("vru") or {}
    vru_funnel: dict[str, Any] = {
        "enabled": bool(vru_cfg.get("enabled", False)),
        "available": False,
        "n_certificates": 0,
        "by_status": {},
        "n_issued_eligible": 0,
        "n_confirmed_audits_day": 0,
        "cert_rate_vs_confirmed": None,
        "note": "Ops funnel — not evaluate.py / P@20.",
    }
    if audits is not None and len(audits):
        a = audits.copy()
        if "alert_date" in a.columns:
            a["_d"] = pd.to_datetime(a["alert_date"], errors="coerce")
            day_aud = a[a["_d"] == day]
        else:
            day_aud = a.iloc[0:0]
        if len(day_aud) and "outcome" in day_aud.columns:
            oc = day_aud["outcome"].astype(str)
            vru_funnel["n_confirmed_audits_day"] = int(
                oc.str.contains("Confirmed phantom|Damaged or expired", regex=True, case=False).sum()
            )

    if isinstance(vru_summary, dict):
        vru_funnel["available"] = True
        vru_funnel["n_certificates"] = int(vru_summary.get("n_certificates") or 0)
        vru_funnel["by_status"] = dict(vru_summary.get("by_status") or {})
        vru_funnel["n_issued_eligible"] = int(vru_summary.get("n_replenishment_eligible_issued") or 0)
        n_conf = int(vru_funnel["n_confirmed_audits_day"] or 0)
        if n_conf:
            vru_funnel["cert_rate_vs_confirmed"] = round(
                float(vru_funnel["n_certificates"]) / float(n_conf), 4
            )

    cb_cfg = innov.get("count_budget") or {}
    cb_funnel: dict[str, Any] = {
        "enabled": bool(cb_cfg.get("enabled", False)),
        "available": False,
        "n_planned": 0,
        "n_planned_and_done": 0,
        "coverage": None,
        "count_now_coverage": None,
        "count_now_done_coverage": None,
        "minutes_used": None,
        "budget_minutes": None,
        "note": "Ops labor plan — not evaluate.py / P@20.",
    }
    if isinstance(count_budget_summary, dict):
        cb_funnel["available"] = True
        for k in (
            "n_planned",
            "n_planned_and_done",
            "coverage",
            "count_now_coverage",
            "count_now_done_coverage",
            "minutes_used",
            "budget_minutes",
        ):
            if k in count_budget_summary and count_budget_summary[k] is not None:
                cb_funnel[k] = count_budget_summary[k]

    egi_c = innov.get("egi") or {}
    egi_funnel: dict[str, Any] = {
        "enabled": bool(egi_c.get("enabled", False)),
        "llm_enabled": bool(egi_c.get("llm_enabled", False)),
        "available": False,
        "n_scored": 0,
        "citation_valid_rate": None,
        "insufficient_ledger_rate": None,
        "note": "EGI ops metrics — not evaluate.py / P@20.",
    }
    if isinstance(egi_summary, dict):
        egi_funnel["available"] = True
        for k in (
            "n_scored",
            "citation_valid_rate",
            "insufficient_ledger_rate",
            "primary_check_rate",
            "n_llm_used",
            "n_llm_fallback_to_rules",
        ):
            if k in egi_summary and egi_summary[k] is not None:
                egi_funnel[k] = egi_summary[k]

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
        "vru": vru_funnel,
        "count_budget": cb_funnel,
        "egi": egi_funnel,
        "suppress_quality": suppress_quality,
        "guardrails": {
            "cspi_affects_submission": bool(cspi_cfg.get("affects_submission", False)),
            "adaptive_affects_ranking": bool(ad.get("affects_ranking", False)),
            "vru_affects_ranking": bool(vru_cfg.get("affects_ranking", False)),
            "vru_affects_submission": bool(vru_cfg.get("affects_submission", False)),
            "count_budget_affects_ranking": bool(cb_cfg.get("affects_ranking", False)),
            "count_budget_affects_submission": bool(cb_cfg.get("affects_submission", False)),
            "egi_affects_ranking": bool(egi_c.get("affects_ranking", False)),
            "egi_affects_submission": bool(egi_c.get("affects_submission", False)),
            "note": "Innovation flags must stay false while pre70_lock is on.",
        },
    }


def load_locked_p20(reports_dir) -> float | None:
    from pathlib import Path

    p = Path(reports_dir) / "official_score_dev.json"
    blob = read_json(p) if p.exists() else None
    if blob and blob.get("primary_score") is not None:
        return float(blob["primary_score"])
    return None
