# Experiment log — precision ladder toward P@20 ≥ 0.60

Leakage: injection val for selection; public labels train-only; hidden test never for tuning.
`training.ship_models: false` during ladder — promote only via `--promote-if-gate` after P@20 ≥ 0.60.

## Official / shortlist baseline (E0)

| Metric | Value |
|---|---:|
| Precision@20 (official) | **0.433052** (live re-score ~0.4347) |
| Precision@5 / @8 (local) | **0.731 / 0.656** |
| Ceiling P@20 | **0.8656** |
| Episode recall | **~0.25** |

Freeze: `reports/e0_freeze/LATEST/` · `models/e0_freeze/20261030T104017Z/`

## Ladder progress

| Step | Result | P@20 | Notes |
|---|---|---:|---|
| 0 Freeze + FP file | **done** | 0.435 | 23 160 FP ranks 9–20; 3 381 missed 21–40 |
| **1A fp_demote v1** | **KILL** | **0.4138** | peers≥0.7+frozen≥7+streak≥5@0.85 hit true phantoms |
| **1A fp_demote v2** | **KEEP (neutral)** | **0.4347** | medium + cover≥14 + streak≥10 @0.90; holds E0, no lift |
| **1B quarantine** | **done** | — | display `FROZEN_PEERS_LONG_STREAK`; submission filter still **off** |
| **1C FP_inventory** | **KEEP** | **0.4377** | +0.3 pp vs live E0; archived `models/experiments/FP_inventory/` |
| 1C FP_peer / demand / combined | pending | — | only if prior pack keeps |
| 2A class-weight grid | pending | — | on feature winner |
| 2B early_label_weight | pending | — | currently **off** in real.yaml for isolation |
| 2C graded LTR | pending | — | keep/kill on injection |
| 3A eligibility audit | pending | — | `audit_candidate_eligibility.py` |
| 3B hybrid weight grid | pending | — | `grid_hybrid_weight.py` score-only |
| 3C strata retune | pending | — | after model change |
| 4 protected Top-8 | pending | — | membership gate required |
| 5 promote shipped | **blocked** until P@20 ≥ 0.60 | — | |
| 6 Count-now Top-5 product lane | pending | — | ops SLA parallel to metric |

## Kill / keep rules

- Kill step if public P@20 < **0.41**
- Kill feature pack if public P@20 < E0 − 1.5 pp
- Never overwrite `models/shipped` from ladder; use `models/experiments/<id>/`
- Protected merge must pass `unchanged_order` for Top-8

## Operator commands

```powershell
cd D:\R1\PhantomGuard\FULL_CODE
# 1A already scored. Retrains:
py -3.11 scripts/run_precision_ladder.py --step FP_inventory
py -3.11 scripts/run_precision_ladder.py --step FP_peer
# …
py -3.11 scripts/audit_candidate_eligibility.py --config configs/real.yaml
py -3.11 scripts/grid_hybrid_weight.py --config configs/real.yaml
py -3.11 scripts/run_precision_ladder.py --promote-if-gate   # only if P@20>=0.60
```

Append-only machine log: `docs/PRECISION_LADDER_LOG.jsonl`
