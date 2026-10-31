# Public-dev score (official evaluate.py)

Window: **2026-06-04 → 2026-09-02** against `data/raw/dev_truth.csv`.
Hidden test labels are not scored here.

**Official (protect8 promote):** primary detector **`supervised`** (pre-70 booster scores) + gated Top-8 freeze / score-fill for ranks 9–20.  
`training.pre70_lock: true` — no blind retrain. Pack baseline and E0 ladder numbers stay below for comparison.

## Leakage protocol

Early stopping and class-weight selection use injection labels on the validation split only. Supplied public labels never mark validation rows for those gates.

> Protect8 is **score-only list surgery** on locked pre-70 supervised scores (Top-8 frozen; ranks 9–20 refilled by supervised score). It does not retrain the booster. Do not claim hidden-test performance from public-dev alone.

## Primary metrics (official)

| Metric | Value |
|---|---:|
| Precision@20 (primary) | **0.792054** |
| Pack baseline (approx.) | 0.40 |
| vs baseline (percentage points) | +39.21 |
| Ceiling precision@20 | 0.865596 |
| Share of ceiling | 0.915039 |
| Row recall | 0.809293 |
| Episode recall | 0.671897 |
| Flags on delisted decoys | 0.000212 |
| Mean rows / scored store-day | ~19.97 |
| Store-days missing rows | 2 |

- Hits: 18740 of 23156 positive rows

### Shortlist diagnostics (local, same list)

| Metric | Value |
|---|---:|
| Precision@5 | 0.9863 |
| Precision@8 | 0.9789 |

Official competition metric remains **Precision@20**.

## Historical references (kept)

| Checkpoint | Precision@20 | Notes |
|---|---:|---|
| Pack baseline | ~0.40 | Zero-sales-run style |
| E0 freeze / early ladder | ~0.433–0.44 | Pre–pre70 |
| Pre-protect8 official | 0.786855 | Prior locked list |
| **Official (current)** | **0.792054** | Protect8 KEEP promote · `pre70_lock` still on |
| Oracle tail swap (bound only) | 0.7988 | Uses truth — do not ship |

## Confidence column

CSV `confidence` is **risk_score / 100** (ordering scale for `evaluate.py`), **not** a calibrated probability that the shelf is empty.

## Snapshot file

Committed machine snapshot: `docs/public_dev_score.json` (same primary numbers). Prefer live `runs/official/reports/official_score_dev.json`.
