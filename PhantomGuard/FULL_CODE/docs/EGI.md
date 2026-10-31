# Evidence-Grounded Investigation (EGI)

**Status:** Phases 0–2 implemented (rules-only). Does **not** change Top-20, LightGBM, or official P@20.  
**LLM:** `innovations.egi.llm_enabled` stays **false** until a later gated phase.

## Phase 0 — Data honesty gate (passed with limits)

### What the TalentAP pack provides

| Source | Available | Use in EGI |
|---|---|---|
| Daily `units_sold` | Yes | Sales silence, surprise |
| Daily `on_hand_eod` | Yes | System stock, frozen stock, snapshot residual |
| Promo / holiday flags | Yes | Promo-with-zero caveats |
| Peer / chain features | Yes | Chain-wide vs local |
| Engineered `inferred_receipt` / `receipt_before_streak` | Yes (inferred from stock jumps) | Hypothesis only — **not** a GRN line |
| Cause hints / reason codes | Yes | Seed hypotheses |
| App audits / dual-count / VRU | Yes (ops DB) | Ground-truth checks already done |
| PO/GRN receipts | **No** | Forbidden claim |
| Adjustments / returns / transfers | **No** | Forbidden claim |
| True shelf vs backroom locations | **No** until inspection | Discriminating check |

### Hypothesis → evidence matrix

| Hypothesis | Distinguishable with pack? | Required evidence |
|---|---|---|
| Misplacement (in store, not shelf) | Partial | High on-hand + zero streak + peers selling; needs shelf/backroom check |
| Shrink-like silence (fast/medium mover) | Partial | Velocity + surprise; inspection confirms empty/damage |
| Inferred stock-jump before silence | Partial | `receipt_before_streak` / residual — **must say inferred** |
| Chain / supply / delist | Stronger | Low `peer_ratio_7` / trend |
| Slow-mover noise | Stronger | Slow velocity + mild surprise |
| Store-wide disruption | Stronger | High `store_zero_share` |
| Typed receiving / adjust / transfer history | **No** | Ledger absent → emit `insufficient_ledger` unknown |

### Non-claims

- No reconstructed inventory ledger.  
- No invented GRN/adjust/return/transfer events.  
- Snapshot residual ≠ receipt.  
- Hypotheses are **unconfirmed** until physical inspection (and VRU where enabled).

## Phases

| Phase | Deliverable | Status |
|---|---|---|
| 0 | This doc + config | Done |
| 1 | `src/egi` evidence pack | Done |
| 2 | Rule hypotheses + discriminating next check + SKU UI | Done |
| 3 | Optional LLM editor + citation gate (`llm_enabled: false`) | Done (off by default) |
| 4 | `scripts/measure_egi.py` → `reports/egi_metrics.json` | Done |
| 5 | Overview KPIs + docs glue | Done |

### Phase 3 — LLM (opt-in)

Set `innovations.egi.llm_enabled: true` and export `PHANTOMGUARD_EGI_LLM_API_KEY` (or `OPENAI_API_KEY`).  
LLM output is discarded unless every `cited_evidence_id` exists in the pack. Failures fall back to rules.  
Logs (no secrets): `reports/egi_llm_log.jsonl` when a sink path is passed.

### Phase 4 — Measure

```powershell
py -3.11 scripts/measure_egi.py --config configs/real.yaml --limit 100
```

## Config

`configs/real.yaml` → `innovations.egi` (`affects_ranking` / `affects_submission` / default `llm_enabled` must stay false for demos).
