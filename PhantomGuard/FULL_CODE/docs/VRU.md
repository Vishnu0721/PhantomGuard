# Verified Replenishment Unlock (VRU)

**Status:** Implemented (ops-only). Does **not** change Top-20, LightGBM, or official P@20.

## Policy (V0)

A **Clearance Certificate** is the only artifact that may authorize:

1. A stock-adjustment proposal (existing WP2.2 flow), and  
2. `replenishment_eligible = true` in the ERP stub unlock packet.

The ML risk score alone **never** unlocks replenishment.

### Issue rules (all required when `innovations.vru.enabled`)

| Check | Default |
|---|---|
| Confirmed shortage outcome | `Confirmed phantom - shelf empty` or `Damaged or expired stock found` |
| Physical count present | `units_found` and/or `corrected_on_hand` |
| Dual-count cleared | Same rule as `ops.dual_count_gap_rupees` (pending gate blocks) |
| Cause code | Manager must pick a cause |
| Backroom checked | Checkbox must be true |
| Certificate TTL | 48 hours (`certificate_ttl_hours`) |

Admin may revoke; adjustment approver consumes the certificate when approving the proposal.

### Non-claims

- No live ERP mutation (stub JSONL only).  
- No goods-receipt / transfer ledger reconstruction (pack has sales + on-hand EOD only).  
- Official public-dev P@20 remains evaluate.py / protect8 promote path.

## Config

See `configs/real.yaml` → `innovations.vru`.

## Measure

`scripts/measure_innovations.py` / Executive Overview innovation expander include VRU funnel counts. Ranking guardrail: `affects_ranking` / `affects_submission` must stay false.
