# Public-dev score (official evaluate.py)

Window: **2026-06-04 → 2026-09-02** against `data/raw/dev_truth.csv`.
Hidden test labels are not scored here.

## Leakage protocol

Early stopping and class-weight selection use injection labels on the validation split only. Supplied public labels never mark validation rows.

## Primary metrics

| Metric | Value |
|---|---:|
| Precision@20 (primary) | 0.433052 |
| Pack baseline (approx.) | 0.40 |
| vs baseline (percentage points) | 3.31 |
| Ceiling precision@20 | 0.865596 |
| Share of ceiling | 0.500293 |
| Row recall | 0.442477 |
| Episode recall | 0.253138 |
| Flags on delisted decoys | 0.001228 |
| Mean rows / scored store-day | 19.966 |
| Store-days missing rows | 2 |

- Submitted rows scored: 23620
- Hits: 10246 of 23156 positive rows

## Confidence column

CSV `confidence` is **risk_score / 100** (ordering scale for `evaluate.py`), **not** a calibrated probability that the shelf is empty.

## Day-to-day list behaviour

- Consecutive store-day pairs: 2,243
- Mean Jaccard overlap with previous day: 66.5%
- Mean share of SKUs new vs previous day: 21.0%
- Jaccard = |list_t ∩ list_{t-1}| / |union| per store on consecutive calendar days. High overlap means sticky lists; high share_new means rotation.

## Fairness slices (Responsibility)

Mean per-store precision@20 by store format:

| Format | Mean P@20 | Stores |
|---|---:|---:|
| Express | 0.3728 | 4 |
| Hyper | 0.4825 | 5 |
| Market | 0.4315 | 4 |

Mean per-store precision@20 by city tier:

| City tier | Mean P@20 | Stores |
|---|---:|---:|
| 1 | 0.4843 | 6 |
| 2 | 0.4292 | 5 |
| 3 | 0.2891 | 2 |

Mean of evaluate.py per-store precision@20 (already averaged over that store's days).

## Episode timing (Phase 3 local diagnostic)

- Episodes: 2,848 · detected 725 · missed 2,123
- Episode recall: 0.2546
- Early catch (delay ≤ 1d) share of all: 0.0657
- Late catch share of all: 0.1889
- Median detection delay (detected only): 3.0
- early = first top-K hit within early_max_delay_days of episode start; late = detected later; missed = never in top-K on any episode day.

## Time-window slices (Phase 3)

| Slice | Start | End | P@K (local) | Episode recall | Alerts |
|---:|---|---|---:|---:|---:|
| 1 | 2026-06-04 | 2026-07-03 | 0.4297 | 0.2814 | 7780 |
| 2 | 2026-07-04 | 2026-08-02 | 0.4436 | 0.2843 | 7800 |
| 3 | 2026-08-03 | 2026-09-02 | 0.4282 | 0.2729 | 8040 |

Local metrics_from_alerts on equal calendar thirds, restricted to stores present in truth — not a second official evaluate.py run.

## List priority (Phase 1–2)

- Enabled: **True**
- Soft multipliers only (early urgency / promo boost / slow demote). Missing sales are never treated as zero.

## Phase 5 + early-catch A–D (code in; measure carefully)

| Piece | Status |
|---|---|
| A Stratified Top-20 | Enabled with **score floor** vs safe tail (aggressive 14/6 hurt P@20→41.1%; tuned 16/4@0.92 ≈ holds P@20) |
| B Early injection weights | Config on (`early_label_weight`); needs full retrain to affect panel |
| C Graded LTR | Behind `graded_lambdarank_experiment`; kept only if injection P@K wins |
| D Demand promo×DoW | Mild factor in statistical demand; needs retrain to rescore surprise |

**Do not claim episode-recall “skyrocket” from A alone** — public-dev after A tune is ~same P@20 with only a tiny episode move. B–D need `run_pipeline.py` before judging.

## Revenue disclaimer

Any ₹ figures elsewhere in the app/report apply assumptions to **all alerts**, not confirmed hits, and use an assumed recovery rate. Do not treat them as measured savings.
