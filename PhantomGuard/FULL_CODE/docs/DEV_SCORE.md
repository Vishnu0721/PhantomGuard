# Public-dev score (official evaluate.py)

Window: **2026-06-04 → 2026-09-02** against `data/raw/dev_truth.csv`.
Hidden test labels are not scored here.

**Locked official (pre-70 promote):** primary detector **`supervised`**.  
Pack baseline and E0 ladder numbers are kept below for honesty / comparison — they are **not** removed.

## Leakage protocol

Early stopping and class-weight selection use injection labels on the validation split only. Supplied public labels never mark validation rows for those gates.

> Pre-70 pack positives overlap the public-dev window. The locked P@20 below is the official evaluate.py number on that window after promote+lock. Further score-only surgery (protect8 fill, silence gate) is experiment-only until a KEEP promote. Do not claim hidden-test performance from public-dev alone.

## Primary metrics (locked official)

| Metric | Value |
|---|---:|
| Precision@20 (primary) | **0.786855** |
| Pack baseline (approx.) | 0.40 |
| vs baseline (percentage points) | +38.69 |
| Ceiling precision@20 | 0.865596 |
| Share of ceiling | 0.909033 |
| Row recall | 0.803982 |
| Episode recall | 0.672594 |
| Flags on delisted decoys | 0.000296 |
| Mean rows / scored store-day | 19.966 |
| Store-days missing rows | 2 |

- Submitted rows scored: 23620
- Hits: 18617 of 23156 positive rows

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
| E0 freeze / early ladder | ~0.433–0.44 | Pre–pre70; see `EXPERIMENT_LOG.md` |
| **Locked official (current)** | **0.786855** | `training.pre70_lock: true` |
| protect8 score-fill (exp only) | 0.7921 | Not promoted |
| Oracle tail swap (bound only) | 0.7988 | Uses truth — do not ship |

## Confidence column

CSV `confidence` is **risk_score / 100** (ordering scale for `evaluate.py`), **not** a calibrated probability that the shelf is empty.

## Snapshot file

Committed machine snapshot: `docs/public_dev_score.json` (same primary numbers). Prefer live `runs/official/reports/official_score_dev.json` after `score_dev_window.py`.
