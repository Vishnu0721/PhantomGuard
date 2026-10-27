# PhantomGuard evaluation report

> **SYNTHETIC BENCHMARK.** All numbers below come from locally generated synthetic data. They are not official challenge results and must not be presented as real-world performance.

- Model version: `pg-20261026-193709`
- Primary detector: **hybrid**
- Splits: train <= 2025-12-31, validation <= 2026-03-31, test <= 2026-06-30

## Demand estimation (validation split, Poisson deviance - lower is better)

- statistical: deviance 2.9567, MAE 3.013
- lightgbm: deviance 2.8814, MAE 2.971
- Used: **lightgbm**

## Development validation on injected episodes (validation split, no hidden labels)

Real unlabelled phantoms count as false positives here, so precision is understated. The supervised detector was trained on episodes from the same injection process, which favours it.

| Detector | P@20 | P@20 (/20) | P@20 ceiling | Recall@20 | Event recall | Event recall (reachable) | Median delay (d) | PR-AUC |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| rule | 0.343 | 0.342 | 0.355 | 0.926 | 0.994 | 1.000 | 1.0 | 0.511 |
| statistical | 0.349 | 0.348 | 0.355 | 0.944 | 0.994 | 1.000 | 0.0 | 0.632 |
| supervised | 0.350 | 0.349 | 0.355 | 0.946 | 0.994 | 1.000 | 0.0 | 0.702 |
| hybrid | 0.350 | 0.349 | 0.355 | 0.946 | 0.994 | 1.000 | 0.0 | 0.638 |

## Synthetic hidden-label test (test split, top-20 per store-day)

Precision, its ceiling and PR-AUC use the shelf-check list. When peer sales and the store-wide zero share are available, an item quiet across other stores is taken off every store's list, and a store that is silent that day is left off the list.

| Detector | P@20 | P@20 (/20) | P@20 ceiling | Recall@20 | Event recall | Event recall (reachable) | Median delay (d) | PR-AUC |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| rule | 0.162 | 0.154 | 0.165 | 0.902 | 0.580 | 0.784 | 1.0 | 0.780 |
| statistical | 0.164 | 0.157 | 0.165 | 0.918 | 0.703 | 0.951 | 1.0 | 0.929 |
| supervised | 0.164 | 0.156 | 0.165 | 0.916 | 0.717 | 0.971 | 1.0 | 0.858 |
| hybrid | 0.164 | 0.157 | 0.165 | 0.918 | 0.703 | 0.951 | 1.0 | 0.929 |
| random | 0.141 | 0.133 | 0.165 | 0.770 | 0.652 | 0.882 | 1.0 | 0.135 |

`random` is a reference point: its P@20 is the expected precision of picking shelf-check candidates at random (0.141). Picking at random from every item with recorded stock would give 0.037. Recall, event recall and delay for `random` come from one seeded random ranking.

Velocity-band hit rates (primary detector):

- fast: 2755 alerts, hit rate 0.367
- medium: 5507 alerts, hit rate 0.074
- slow: 335 alerts, hit rate 0.000

Per-store results (primary detector, full table in `reports/per_store_test.csv`):

| Store | P@20 | P@20 ceiling | Recall@20 | Event recall | Median delay (d) |
|---|---:|---:|---:|---:|---:|
| VJA105 | 0.095 | 0.095 | 0.891 | 0.667 | 1.0 |
| HYD102 | 0.125 | 0.127 | 0.937 | 0.706 | 0.5 |
| HYD101 | 0.147 | 0.147 | 0.925 | 0.619 | 1.0 |
| CHN104 | 0.157 | 0.157 | 0.938 | 0.852 | 1.0 |
| BLR103 | 0.299 | 0.300 | 0.906 | 0.673 | 1.0 |

A low P@20 with a low ceiling means the store had few phantoms per day, not that the detector missed them.

## Cross-store evidence

- Statistical detector with it: P@20 0.164 (8,597 alerts)
- Statistical detector without it: P@20 0.163 (8,686 alerts)
- Cross-store evidence did not change Precision@K on this test.
- Statistical detector only, same test rows. With: peer damping, and chain-wide or store-silent rows removed from each store's list. Without: peer factor forced to 1 and those rows left on the list. The supervised model is not retrained.


## Revenue-at-risk estimate (test period, primary detector)

- Unique incidents flagged: 4,190 from 8,597 alerts
- Estimated value missed to date: INR 2,604,914
- Estimated recoverable over next 7 days (recovery rate 0.5): INR 5,130,610
- Inspection effort: 430 staff-hours (INR 64,478)
- Estimates from expected demand and stated assumptions; not measured or recovered revenue.
