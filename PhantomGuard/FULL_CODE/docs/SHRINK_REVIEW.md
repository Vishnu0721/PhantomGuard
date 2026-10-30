# Shrink / Loss Review (Plan 1)

**One-liner for judges:** Shrink Review confirms **system stock − physical count** after a store check; the Top‑20 still finds phantoms from sales + system stock. Theft is never auto-claimed.

## Rules (S0)

- Physical counts come **only** from Physical Inspection (`units_found` or `corrected_on_hand`).
- Missing count ≠ 0; no daily physical series in the TalentAP pack.
- `variance = system_on_hand − counted` (positive = shortage gap).
- `theft_claim` is always false in code; cause hints stay unconfirmed.
- Does not change ranking, training, or submission.

## Where it lives

| Surface | Behaviour |
|---|---|
| **Shrink / Loss Review** page | Table of counted audits + KPI cards |
| **SKU Investigation** | System / physical / variance cards when a count exists |
| **Priority Queue** detail | Caption with last count gap or “not counted yet” |
| **Sales Opportunities** | Kept; links here for loss follow-up after counts |

## Empty state

If no inspections include a count, the page tells the manager to record a check — it does not invent discrepancies.
