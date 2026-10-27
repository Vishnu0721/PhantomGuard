# PhantomGuard evaluation report

> **SYNTHETIC BENCHMARK.** All numbers below come from locally generated synthetic data. They are not official challenge results and must not be presented as real-world performance.

- Model version: `pg-20261015-151408`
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
| rule | 0.350 | 0.349 | 0.367 | 0.947 | 1.000 | 1.000 | 1.0 | 0.494 |
| statistical | 0.358 | 0.358 | 0.367 | 0.969 | 1.000 | 1.000 | 0.0 | 0.634 |
| supervised | 0.359 | 0.359 | 0.367 | 0.973 | 1.000 | 1.000 | 0.0 | 0.694 |
| hybrid | 0.359 | 0.359 | 0.367 | 0.973 | 1.000 | 1.000 | 0.0 | 0.640 |

## Synthetic hidden-label test (test split, top-20 per store-day)

| Detector | P@20 | P@20 (/20) | P@20 ceiling | Recall@20 | Event recall | Event recall (reachable) | Median delay (d) | PR-AUC |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| rule | 0.160 | 0.154 | 0.164 | 0.904 | 0.580 | 0.777 | 1.0 | 0.753 |
| statistical | 0.163 | 0.157 | 0.164 | 0.921 | 0.703 | 0.942 | 1.0 | 0.928 |
| supervised | 0.163 | 0.157 | 0.164 | 0.919 | 0.717 | 0.961 | 1.0 | 0.850 |
| hybrid | 0.163 | 0.157 | 0.164 | 0.921 | 0.703 | 0.942 | 1.0 | 0.928 |
| random | 0.138 | 0.132 | 0.164 | 0.761 | 0.645 | 0.864 | 1.0 | 0.133 |

`random` is a reference point: its P@20 is the expected precision of picking eligible candidates at random (0.138). Picking at random from every item with recorded stock would give 0.037. Recall, event recall and delay for `random` come from one seeded random ranking.

Velocity-band hit rates (primary detector):

- fast: 2761 alerts, hit rate 0.366
- medium: 5531 alerts, hit rate 0.075
- slow: 394 alerts, hit rate 0.000

Per-store results (primary detector, full table in `reports/per_store_test.csv`):

| Store | P@20 | P@20 ceiling | Recall@20 | Event recall | Median delay (d) |
|---|---:|---:|---:|---:|---:|
| VJA105 | 0.095 | 0.095 | 0.891 | 0.667 | 1.0 |
| HYD102 | 0.125 | 0.127 | 0.941 | 0.706 | 0.5 |
| HYD101 | 0.140 | 0.140 | 0.925 | 0.619 | 1.0 |
| CHN104 | 0.156 | 0.156 | 0.938 | 0.852 | 1.0 |
| BLR103 | 0.300 | 0.302 | 0.913 | 0.673 | 1.0 |

A low P@20 with a low ceiling means the store had few phantoms per day, not that the detector missed them.


## Revenue-at-risk estimate (test period, primary detector)

- Unique incidents flagged: 4,191 from 8,686 alerts
- Estimated value missed to date: INR 2,609,104
- Estimated recoverable over next 7 days (recovery rate 0.5): INR 5,130,995
- Inspection effort: 434 staff-hours (INR 65,145)
- Estimates from expected demand and stated assumptions; not measured or recovered revenue.
