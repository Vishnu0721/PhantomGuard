# Website / demo guide (PhantomGuard)

Use this when filling TalentAP website fields or walking judges through the Streamlit app.

## Headline numbers (public-dev)

| Field | Value |
|---|---|
| **Precision@20** | **0.792054** (~79.2%) |
| Pack baseline | ~0.40 |
| Ceiling | ~0.866 |
| Primary detector | `supervised` (pre-70 booster + protect8 score-fill) |
| Lock | `training.pre70_lock: true` (no blind retrain) |

Hidden test is organiser-scored — do not claim it equals public-dev.

## Pages to show

1. **Executive Overview** — store health / Top-5 count-now  
2. **Daily Priority Queue** — Top-20 with reasons  
3. **Model Evaluation** — public-dev P@20 (reads `official_score_dev.json`)  
4. **Physical Inspection** — dual-count / case flow  
5. **Chain Investigations (CSPI)** — ops-only; does not change P@20  

## Talking points

- Problem: phantom stock-outs (system stock vs empty shelf).  
- Metric: official `evaluate.py` mean Precision@20 per store-day.  
- Latest official lift: gated **protect8** fill (+0.52 pp vs prior 0.786855) without unlocking the pre-70 model.  
- Confidence in CSV is ranking scale, not P(phantom).  
- **Ops innovations** (not in Top-20): **VRU** — clearance certificate gates adjustment + replenishment unlock stub (`docs/VRU.md`). **Count Budget Optimizer** — advisory store-day labor plan with planned-vs-done (`docs/COUNT_BUDGET.md`). Full write-up: [`PROJECT_REPORT.md`](PROJECT_REPORT.md).
