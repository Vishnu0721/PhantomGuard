"""Phase 2 — rule hypotheses with mandatory citations (no LLM)."""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from src.egi.config import egi_cfg
from src.egi.evidence_pack import index_evidence

STATUS_CONSISTENT = "consistent"
STATUS_WEAK = "weak"
STATUS_CONTRADICTED = "contradicted"
STATUS_UNKNOWN = "unknown"

# Allowed hypothesis vocabulary (pack-honest)
H_MISPLACEMENT = "misplacement_suspected"
H_SHRINK_LIKE = "shrink_like_silence"
H_RECEIPT_INFERRED = "inferred_stock_jump_before_silence"
H_CHAIN = "chain_or_supply"
H_SLOW = "slow_mover_noise"
H_STORE = "store_disruption"
H_INSUFFICIENT = "insufficient_ledger_evidence"

HYPOTHESIS_LABELS = {
    H_MISPLACEMENT: "Misplacement — stock may be in store but not sellable on shelf",
    H_SHRINK_LIKE: "Shrink-like silence — abrupt stop on a normally active SKU (unconfirmed)",
    H_RECEIPT_INFERRED: "Inferred stock jump before silence — not a GRN record",
    H_CHAIN: "Chain / supply / delist pattern — peers also weak",
    H_SLOW: "Slow-mover noise — gaps are common; verify lightly",
    H_STORE: "Store-wide disruption — many SKUs quiet",
    H_INSUFFICIENT: "Insufficient ledger evidence — cannot reconstruct typed movements",
}


class CitationError(ValueError):
    pass


def validate_hypotheses(
    hypotheses: list[dict[str, Any]],
    pack: dict[str, Any],
    *,
    require_citations: bool = True,
) -> list[dict[str, Any]]:
    """Drop/raise on missing citations. Default: filter invalid + mark rejected."""
    idx = index_evidence(pack)
    valid: list[dict[str, Any]] = []
    for h in hypotheses:
        cites = [str(x) for x in (h.get("cited_evidence_ids") or [])]
        missing = [c for c in cites if c not in idx]
        if require_citations and (not cites or missing):
            if missing and not cites:
                continue
            if not cites:
                continue
            # Strip unknown ids; if none left, reject
            cites = [c for c in cites if c in idx]
            if not cites:
                continue
        h2 = dict(h)
        h2["cited_evidence_ids"] = cites
        valid.append(h2)
    return valid


def _find_ids(pack: dict[str, Any], *, prefix: str | None = None, etype: str | None = None, contains: str | None = None) -> list[str]:
    out = []
    for e in pack.get("evidence") or []:
        eid = str(e["evidence_id"])
        if prefix and not eid.startswith(prefix):
            continue
        if etype and e.get("type") != etype:
            continue
        if contains and contains not in eid and contains not in str(e.get("label") or ""):
            continue
        out.append(eid)
    return out


def _alert_val(pack: dict[str, Any], key: str) -> Any:
    eid = None
    for e in pack.get("evidence") or []:
        if e.get("type") == "alert_field" and str(e["evidence_id"]).startswith(f"alert:{key}:"):
            return e.get("value")
    # fallback scan
    for e in pack.get("evidence") or []:
        if e.get("type") == "alert_field" and f"alert:{key}:" in str(e["evidence_id"]):
            return e.get("value")
    return None


def generate_hypotheses(
    pack: dict[str, Any],
    *,
    cfg: dict | None = None,
    alert_row: pd.Series | dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Rule engine → ≤ max_hypotheses, each with citations + missing_evidence."""
    c = egi_cfg(cfg)
    max_h = int(c.get("max_hypotheses", 3))
    require = bool(c.get("require_citations", True))

    def g(key: str, default=None):
        if alert_row is None:
            v = _alert_val(pack, key)
            return default if v is None else v
        if isinstance(alert_row, pd.Series):
            return alert_row[key] if key in alert_row.index else default
        return alert_row.get(key, default)

    cand: list[dict[str, Any]] = []

    # Always surface ledger limit as unknown (honesty)
    honesty_ids = _find_ids(pack, etype="honesty")
    cand.append(
        {
            "id": H_INSUFFICIENT,
            "label": HYPOTHESIS_LABELS[H_INSUFFICIENT],
            "status": STATUS_UNKNOWN,
            "cited_evidence_ids": honesty_ids[:1],
            "missing_evidence": [
                "typed_GRN_receipts",
                "adjustment_vouchers",
                "transfer_documents",
                "return_lines",
            ],
            "priority": 0,  # always consider but may be trimmed if others fill slots — keep if space
            "note": "Pack constraint — not a competing physical story by itself.",
        }
    )

    zs = pd.to_numeric(g("store_zero_share"), errors="coerce")
    if pd.notna(zs) and float(zs) >= 0.5:
        cites = _find_ids(pack, prefix="alert:store_zero_share") + _find_ids(pack, contains="STORE_WIDE")
        cand.append(
            {
                "id": H_STORE,
                "label": HYPOTHESIS_LABELS[H_STORE],
                "status": STATUS_CONSISTENT,
                "cited_evidence_ids": cites,
                "missing_evidence": ["confirm_POS_or_store_hours"],
                "priority": 90,
                "note": "Many SKUs quiet — prefer store ops check before SKU phantom claim.",
            }
        )

    peer = pd.to_numeric(g("peer_ratio_7"), errors="coerce")
    trend = pd.to_numeric(g("trend_ratio"), errors="coerce")
    if (pd.notna(peer) and float(peer) < 0.4) or (pd.notna(trend) and float(trend) < 0.6):
        cites = _find_ids(pack, prefix="alert:peer_ratio_7") + _find_ids(pack, prefix="alert:trend_ratio")
        cites += _find_ids(pack, contains="PEERS_ALSO") + _find_ids(pack, contains="DECLINING")
        cand.append(
            {
                "id": H_CHAIN,
                "label": HYPOTHESIS_LABELS[H_CHAIN],
                "status": STATUS_CONSISTENT,
                "cited_evidence_ids": cites,
                "missing_evidence": ["assortment_or_supply_confirmation"],
                "priority": 85,
                "note": "Peers/trend weak — local shelf walk may be lower yield.",
            }
        )

    if _bool_from(g("receipt_before_streak")) or _find_ids(pack, etype="feature_flag") or _find_ids(
        pack, etype="snapshot_residual"
    ):
        cites = _find_ids(pack, etype="feature_flag") + _find_ids(pack, etype="snapshot_residual")[:3]
        cites += _find_ids(pack, contains="DELIVERY_THEN")
        cand.append(
            {
                "id": H_RECEIPT_INFERRED,
                "label": HYPOTHESIS_LABELS[H_RECEIPT_INFERRED],
                "status": STATUS_WEAK,
                "cited_evidence_ids": cites,
                "missing_evidence": ["actual_GRN_line", "backroom_check", "shelf_count"],
                "priority": 70,
                "note": "Stock-jump inferred only — cannot prove receiving error without GRN.",
            }
        )

    vel = str(g("velocity_band") or "")
    surprise = pd.to_numeric(g("surprise"), errors="coerce")
    if vel == "slow" and (pd.isna(surprise) or float(surprise) < 1.5):
        cites = _find_ids(pack, prefix="alert:velocity_band") + _find_ids(pack, prefix="alert:surprise")
        cites += _find_ids(pack, contains="SLOW_MOVER")
        cand.append(
            {
                "id": H_SLOW,
                "label": HYPOTHESIS_LABELS[H_SLOW],
                "status": STATUS_CONSISTENT,
                "cited_evidence_ids": cites,
                "missing_evidence": ["quick_shelf_glance"],
                "priority": 60,
                "note": "Silence may be normal for slow sellers.",
            }
        )

    if vel in ("fast", "medium") and pd.notna(surprise) and float(surprise) >= 2:
        cites = (
            _find_ids(pack, prefix="alert:velocity_band")
            + _find_ids(pack, prefix="alert:surprise")
            + _find_ids(pack, prefix="alert:zero_streak")
            + _find_ids(pack, contains="UNUSUAL_SILENCE")
        )
        # Contradict if peers also very low
        status = STATUS_CONSISTENT
        if pd.notna(peer) and float(peer) < 0.4:
            status = STATUS_WEAK
        cand.append(
            {
                "id": H_SHRINK_LIKE,
                "label": HYPOTHESIS_LABELS[H_SHRINK_LIKE],
                "status": status,
                "cited_evidence_ids": cites,
                "missing_evidence": ["shelf_count", "damage_check", "backroom_check"],
                "priority": 80,
                "note": "Looks like local phantom/shrink pattern — confirm on floor.",
            }
        )

    on_hand = pd.to_numeric(g("on_hand"), errors="coerce")
    streak = pd.to_numeric(g("zero_streak"), errors="coerce")
    if (
        pd.notna(on_hand)
        and float(on_hand) >= 1
        and pd.notna(streak)
        and float(streak) >= 1
        and (pd.isna(peer) or float(peer) >= 0.7)
    ):
        cites = (
            _find_ids(pack, prefix="alert:on_hand")
            + _find_ids(pack, prefix="alert:zero_streak")
            + _find_ids(pack, prefix="alert:peer_ratio_7")
            + _find_ids(pack, contains="PEERS_SELLING")
            + _find_ids(pack, contains="ZERO_STREAK")
        )
        cand.append(
            {
                "id": H_MISPLACEMENT,
                "label": HYPOTHESIS_LABELS[H_MISPLACEMENT],
                "status": STATUS_CONSISTENT,
                "cited_evidence_ids": cites,
                "missing_evidence": ["shelf_count", "backroom_check"],
                "priority": 88,
                "note": "Peers selling + local silence + system stock — classic misplacement/phantom pattern.",
            }
        )

    # Prefer actionable physical stories; keep honesty unknown if room
    physical = [h for h in cand if h["id"] != H_INSUFFICIENT]
    physical.sort(key=lambda h: (-int(h.get("priority", 0)), h["id"]))
    honesty = [h for h in cand if h["id"] == H_INSUFFICIENT]
    chosen = physical[: max(0, max_h - 1)]
    if honesty and len(chosen) < max_h:
        chosen.append(honesty[0])
    elif not chosen and honesty:
        chosen = honesty[:max_h]

    # Deduplicate by id
    seen = set()
    uniq = []
    for h in chosen:
        if h["id"] in seen:
            continue
        seen.add(h["id"])
        uniq.append(h)

    return validate_hypotheses(uniq, pack, require_citations=require)


def _bool_from(v: Any) -> bool:
    if v is None or (isinstance(v, float) and np.isnan(v)):
        return False
    return bool(v)
