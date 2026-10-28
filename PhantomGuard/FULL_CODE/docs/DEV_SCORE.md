# Public-dev score (official evaluate.py)

Snapshot from `scripts/score_dev_window.py` after the leakage-safe train
(`deterministic` LightGBM, fill-to-20 + closure pads). Re-run the script to refresh
`runs/official/reports/dev_score.md` after any model change.

Window: **2026-06-04 → 2026-09-02** against `data/raw/dev_truth.csv`.
Hidden test labels are not scored here.

## Leakage protocol

Early stopping and class-weight selection use injection labels on the validation split only.
Supplied public labels never mark validation rows. On the TalentAP calendar, `dev_truth`
falls entirely in the val window, so those positives do not enter fitting or stopping.

## Primary metrics

| Metric | Value |
|---|---:|
| Precision@20 (primary) | **0.4346** |
| Pack baseline (approx.) | 0.40 |
| vs baseline (percentage points) | **+3.46** |
| Ceiling precision@20 | 0.8656 |
| Share of ceiling | **0.502** |
| Row recall | 0.4441 |
| Episode recall | 0.2486 |
| Flags on delisted decoys | 0.0012 |
| Mean rows / scored store-day | 19.966 |
| Store-days missing rows | 2 |

The 2 empty scored store-days (`2026-06-27 / STR-D7PR`, `2026-09-02 / STR-FYR2`) have
**no positive on-hand** in the panel that day, so they cannot be padded without inventing stock.

Test-window submission (`submission/R1_predictions.csv`): **14,000** rows = 25 × 28 × 20.

## Confidence column

CSV `confidence` is **risk_score / 100** (ordering scale for `evaluate.py`), **not** a
calibrated probability that the shelf is empty.

## Day-to-day list behaviour

- Consecutive store-day pairs: 2,243
- Mean Jaccard overlap with previous day: **68.0%**
- Mean share of SKUs new vs previous day: **19.9%**

Lists are fairly sticky day-to-day (good for unfinished checks) with about one-fifth of
slots rotating to new SKUs.

## Fairness slices (Responsibility)

Mean per-store precision@20 by store format:

| Format | Mean P@20 | Stores |
|---|---:|---:|
| Express | 0.3738 | 4 |
| Hyper | 0.4846 | 5 |
| Market | 0.4330 | 4 |

Mean per-store precision@20 by city tier:

| City tier | Mean P@20 | Stores |
|---|---:|---:|
| 1 | 0.4864 | 6 |
| 2 | 0.4309 | 5 |
| 3 | 0.2888 | 2 |

Tier-3 stores are weaker on this public window — call that out honestly in the write-up.

## Revenue disclaimer

Any ₹ figures in the app/report apply assumptions to **all alerts**, not confirmed hits,
and use an assumed recovery rate. Do not treat them as measured savings.
