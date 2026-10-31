"""Phase 4 — offline EGI measurement (ops only; not evaluate.py / P@20)."""

from __future__ import annotations

from typing import Any

import pandas as pd

from src.egi.config import egi_cfg
from src.egi.investigate import investigate_alert
from src.egi.next_check import CHECK_NO_LEDGER


def measure_egi_batch(
    alerts: pd.DataFrame,
    *,
    cfg: dict | None = None,
    audits: pd.DataFrame | None = None,
    series_by_key: dict[tuple[str, str], pd.DataFrame] | None = None,
    limit: int = 100,
    official_p20: float | None = None,
) -> dict[str, Any]:
    """Score up to `limit` alert rows for citation / honesty / check coverage."""
    c = egi_cfg(cfg)
    if alerts is None or len(alerts) == 0:
        return {
            "available": False,
            "n_scored": 0,
            "official_p20_locked": official_p20,
            "note": "No alerts to score.",
        }

    df = alerts.copy()
    if "rank" in df.columns:
        df = df.sort_values(["date", "store_id", "rank"])
    sample = df.head(int(limit))

    n = 0
    n_with_hyp = 0
    n_cited_ok = 0
    n_insufficient = 0
    n_primary_check = 0
    n_no_ledger_check = 0
    n_llm_used = 0
    n_llm_fallback = 0
    n_audit_overlap = 0

    for _, row in sample.iterrows():
        n += 1
        key = (str(row["store_id"]), str(row["sku_id"]))
        series = (series_by_key or {}).get(key)
        out = investigate_alert(
            row,
            series=series,
            audits=audits,
            day=row.get("date"),
            cfg=cfg,
        )
        hyps = out.get("hypotheses") or []
        if hyps:
            n_with_hyp += 1
        pack_ids = set((out.get("pack") or {}).get("evidence_ids") or [])
        all_cited = True
        for h in hyps:
            cites = h.get("cited_evidence_ids") or []
            if not cites or any(cid not in pack_ids for cid in cites):
                all_cited = False
                break
        if hyps and all_cited:
            n_cited_ok += 1
        if any(h.get("id") == "insufficient_ledger_evidence" for h in hyps):
            n_insufficient += 1
        primary = ((out.get("next_checks") or {}).get("primary") or {}).get("check_id")
        if primary:
            n_primary_check += 1
        checks = (out.get("next_checks") or {}).get("checks") or []
        if any(ch.get("check_id") == CHECK_NO_LEDGER for ch in checks):
            n_no_ledger_check += 1
        if out.get("llm_used"):
            n_llm_used += 1
        if (out.get("llm") or {}).get("fallback"):
            n_llm_fallback += 1

        if audits is not None and len(audits):
            a = audits
            hit = a[
                (a["store_id"].astype(str) == key[0])
                & (a["sku_id"].astype(str) == key[1])
            ]
            if len(hit):
                n_audit_overlap += 1

    def rate(num: int, den: int) -> float | None:
        return round(num / den, 4) if den else None

    return {
        "available": True,
        "n_scored": n,
        "n_with_hypotheses": n_with_hyp,
        "citation_valid_rate": rate(n_cited_ok, n),
        "insufficient_ledger_rate": rate(n_insufficient, n),
        "primary_check_rate": rate(n_primary_check, n),
        "no_ledger_check_rate": rate(n_no_ledger_check, n),
        "n_with_prior_audit": n_audit_overlap,
        "llm_enabled": bool(c.get("llm_enabled", False)),
        "n_llm_used": n_llm_used,
        "n_llm_fallback_to_rules": n_llm_fallback,
        "official_p20_locked": official_p20,
        "policy_version": c.get("policy_version"),
        "note": "Ops measurement only — not evaluate.py / P@20.",
        "guardrails": {
            "affects_ranking": bool(c.get("affects_ranking", False)),
            "affects_submission": bool(c.get("affects_submission", False)),
        },
    }
