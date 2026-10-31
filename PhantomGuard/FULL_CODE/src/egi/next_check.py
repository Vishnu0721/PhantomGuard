"""Phase 2 — discriminating next checks from competing hypotheses."""

from __future__ import annotations

from typing import Any

from src.egi.hypotheses import (
    H_CHAIN,
    H_INSUFFICIENT,
    H_MISPLACEMENT,
    H_RECEIPT_INFERRED,
    H_SHRINK_LIKE,
    H_SLOW,
    H_STORE,
)

CHECK_SHELF = "shelf_count"
CHECK_BACKROOM = "backroom_check"
CHECK_DAMAGE = "damage_check"
CHECK_DUAL = "dual_count_if_high_gap"
CHECK_STORE_OPS = "store_ops_review"
CHECK_CHAIN = "chain_assortment_review"
CHECK_LIGHT = "light_verify_only"
CHECK_NO_LEDGER = "do_not_invent_ledger"

CHECK_LABELS = {
    CHECK_SHELF: "Count sellable units on shelf",
    CHECK_BACKROOM: "Check backroom / overflow / promo bay",
    CHECK_DAMAGE: "Check for damaged or expired stock",
    CHECK_DUAL: "If gap ₹ is high, complete dual-count (maker-checker)",
    CHECK_STORE_OPS: "Review store-wide POS / hours / outage before SKU phantoms",
    CHECK_CHAIN: "Escalate assortment / DC supply — peers also weak",
    CHECK_LIGHT: "Quick glance only — likely slow-mover noise",
    CHECK_NO_LEDGER: "Do not invent GRN/adjust/transfer lines — pack has none",
}


def recommend_discriminating_checks(
    hypotheses: list[dict[str, Any]],
    *,
    dual_pending: bool = False,
) -> dict[str, Any]:
    """Return ordered checks that separate open hypotheses."""
    ids = {str(h.get("id")) for h in hypotheses}
    checks: list[dict[str, Any]] = []

    def add(code: str, reason: str, separates: list[str]) -> None:
        checks.append(
            {
                "check_id": code,
                "label": CHECK_LABELS.get(code, code),
                "reason": reason,
                "separates_hypotheses": separates,
            }
        )

    # Honesty always
    if H_INSUFFICIENT in ids:
        add(
            CHECK_NO_LEDGER,
            "Ledger absent — distinguish only via physical / ops evidence",
            [H_INSUFFICIENT, H_RECEIPT_INFERRED],
        )

    if H_STORE in ids:
        add(CHECK_STORE_OPS, "Store-wide silence dominates local phantom story", [H_STORE, H_SHRINK_LIKE])

    if H_CHAIN in ids:
        add(CHECK_CHAIN, "Peer weakness favors chain/supply over local shrink", [H_CHAIN, H_MISPLACEMENT, H_SHRINK_LIKE])

    if H_SLOW in ids and H_SHRINK_LIKE not in ids and H_MISPLACEMENT not in ids:
        add(CHECK_LIGHT, "Low surprise slow mover — avoid heavy labor", [H_SLOW])

    if H_MISPLACEMENT in ids or H_RECEIPT_INFERRED in ids:
        add(
            CHECK_SHELF,
            "Shelf emptiness vs system stock separates misplacement / phantom",
            [H_MISPLACEMENT, H_RECEIPT_INFERRED, H_SHRINK_LIKE],
        )
        add(
            CHECK_BACKROOM,
            "Backroom find would favor misplacement / putaway miss over shrink",
            [H_MISPLACEMENT, H_RECEIPT_INFERRED, H_SHRINK_LIKE],
        )

    if H_SHRINK_LIKE in ids:
        add(CHECK_SHELF, "Confirm empty shelf for shrink-like silence", [H_SHRINK_LIKE, H_SLOW])
        add(CHECK_DAMAGE, "Damaged/expired stock vs pure empty shelf", [H_SHRINK_LIKE, H_MISPLACEMENT])

    if dual_pending or H_MISPLACEMENT in ids or H_SHRINK_LIKE in ids:
        add(
            CHECK_DUAL,
            "High ₹ gap still requires second counter / LP override (existing WP2.1)",
            [H_MISPLACEMENT, H_SHRINK_LIKE],
        )

    # Dedupe by check_id preserving order
    seen = set()
    ordered = []
    for ch in checks:
        if ch["check_id"] in seen:
            continue
        seen.add(ch["check_id"])
        ordered.append(ch)

    primary = ordered[0] if ordered else {
        "check_id": CHECK_SHELF,
        "label": CHECK_LABELS[CHECK_SHELF],
        "reason": "Default — verify shelf vs system stock",
        "separates_hypotheses": sorted(ids),
    }
    return {
        "primary": primary,
        "checks": ordered,
        "n_checks": len(ordered),
    }
