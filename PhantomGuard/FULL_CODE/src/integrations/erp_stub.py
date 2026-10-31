"""ERP / replenishment adapter stub (WP2.2 + Phase 6 CSPI hooks).

Logs what *would* be posted to an inventory system. Never mutates ERP or
official prediction files. Replace with a real adapter later.

Phase 6: supplier / DC / ASN lookups return empty until ERP is wired —
CSPI must not invent those fields.
"""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

log = logging.getLogger("phantomguard.erp_stub")


def lookup_supply_chain_context(
    *,
    sku_id: str,
    store_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Phase 6 stub — real supplier/DC/batch joins land here later."""
    return {
        "sku_id": str(sku_id),
        "store_ids": [str(s) for s in (store_ids or [])],
        "supplier_id": None,
        "distribution_centre": None,
        "last_asn_batch": None,
        "available": False,
        "live": False,
        "note": "ERP not connected — CSPI uses peer/promo/frozen hypotheses only.",
    }


def _append_sink(payload: dict[str, Any], sink_path: str | Path | None) -> None:
    if sink_path is None:
        return
    path = Path(sink_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(payload) + "\n")


def would_post_adjustment(
    *,
    proposal_id: int,
    store_id: str,
    sku_id: str,
    proposed_on_hand: float,
    reason: str,
    approved_by: str,
    sink_path: str | Path | None = None,
    certificate_id: str | None = None,
    replenishment_eligible: bool | None = None,
) -> dict[str, Any]:
    """Record a would-be ERP adjustment. Returns the payload for tests/UI."""
    payload = {
        "action": "POST /inventory/adjustments",
        "at": datetime.now(UTC).replace(microsecond=0).isoformat(),
        "proposal_id": int(proposal_id),
        "store_id": str(store_id),
        "sku_id": str(sku_id),
        "proposed_on_hand": float(proposed_on_hand),
        "reason": (reason or "")[:300],
        "approved_by": approved_by,
        "certificate_id": certificate_id,
        "replenishment_eligible": replenishment_eligible,
        "live": False,
        "note": "Stub only — no ERP mutation performed.",
    }
    log.info("erp_stub would_post_adjustment %s", payload)
    _append_sink(payload, sink_path)
    return payload


def would_post_replenishment_unlock(
    *,
    certificate_id: str,
    store_id: str,
    sku_id: str,
    proposed_on_hand: float | None,
    cause_code: str | None,
    evidence_hash: str | None,
    valid_until: str | None,
    policy_version: str | None,
    approved_by: str,
    sink_path: str | Path | None = None,
    unlock_packet: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Record a would-be replenishment unlock (VRU). Requires certificate_id."""
    if not certificate_id:
        raise ValueError("certificate_id required for replenishment unlock stub")
    payload = {
        "action": "POST /inventory/replenishment-unlock",
        "at": datetime.now(UTC).replace(microsecond=0).isoformat(),
        "certificate_id": str(certificate_id),
        "store_id": str(store_id),
        "sku_id": str(sku_id),
        "proposed_on_hand": proposed_on_hand,
        "cause_code": cause_code,
        "evidence_hash": evidence_hash,
        "valid_until": valid_until,
        "policy_version": policy_version,
        "replenishment_eligible": True,
        "approved_by": approved_by,
        "live": False,
        "note": "VRU stub — unlock packet logged only; no live ERP.",
    }
    if unlock_packet:
        payload["packet"] = unlock_packet
    log.info("erp_stub would_post_replenishment_unlock %s", payload)
    _append_sink(payload, sink_path)
    return payload
