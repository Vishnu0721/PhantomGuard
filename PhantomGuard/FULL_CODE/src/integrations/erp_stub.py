"""ERP / replenishment adapter stub (WP2.2).

Logs what *would* be posted to an inventory system. Never mutates ERP or
official prediction files. Replace with a real adapter later.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

log = logging.getLogger("phantomguard.erp_stub")


def would_post_adjustment(
    *,
    proposal_id: int,
    store_id: str,
    sku_id: str,
    proposed_on_hand: float,
    reason: str,
    approved_by: str,
    sink_path: str | Path | None = None,
) -> dict[str, Any]:
    """Record a would-be ERP adjustment. Returns the payload for tests/UI."""
    payload = {
        "action": "POST /inventory/adjustments",
        "at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "proposal_id": int(proposal_id),
        "store_id": str(store_id),
        "sku_id": str(sku_id),
        "proposed_on_hand": float(proposed_on_hand),
        "reason": (reason or "")[:300],
        "approved_by": approved_by,
        "live": False,
        "note": "Stub only — no ERP mutation performed.",
    }
    log.info("erp_stub would_post_adjustment %s", payload)
    if sink_path is not None:
        path = Path(sink_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(payload) + "\n")
    return payload
