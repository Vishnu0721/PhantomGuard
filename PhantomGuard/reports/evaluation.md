# PhantomGuard evaluation report

> **SYNTHETIC BENCHMARK.** All numbers below come from locally generated synthetic data. They are not official challenge results and must not be presented as real-world performance.

- Model version: `pg-20261012-221757`
- Primary detector: **hybrid**
- Splits: train <= 2025-12-31, validation <= 2026-03-31, test <= 2026-06-30

## Demand estimation (validation split, Poisson deviance - lower is better)

- statistical: deviance 1.8770, MAE 1.602
- lightgbm: deviance 1.6824, MAE 1.488
- Used: **lightgbm**

## Development validation on injected episodes (validation split, no hidden labels)

Real unlabelled phantoms count as false positives here, so precision is understated. The supervised detector was trained on episodes from the same injection process, which favours it.

| Detector | P@20 | P@20 (/20) | P@20 ceiling | Recall@20 | Event recall | Event recall (reachable) | Median delay (d) | PR-AUC |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| rule | 0.310 | 0.310 | 0.387 | 0.790 | 0.954 | 0.954 | 4.0 | 0.292 |
| statistical | 0.340 | 0.340 | 0.387 | 0.869 | 0.960 | 0.960 | 0.0 | 0.521 |
| supervised | 0.361 | 0.361 | 0.387 | 0.922 | 0.989 | 0.989 | 1.0 | 0.641 |
| hybrid | 0.346 | 0.346 | 0.387 | 0.885 | 0.971 | 0.971 | 1.0 | 0.542 |

## Synthetic hidden-label test (test split, top-20 per store-day)

| Detector | P@20 | P@20 (/20) | P@20 ceiling | Recall@20 | Event recall | Event recall (reachable) | Median delay (d) | PR-AUC |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| rule | 0.173 | 0.173 | 0.194 | 0.814 | 0.319 | 0.423 | 2.0 | 0.523 |
| statistical | 0.181 | 0.181 | 0.194 | 0.855 | 0.537 | 0.711 | 1.0 | 0.854 |
| supervised | 0.181 | 0.181 | 0.194 | 0.855 | 0.479 | 0.634 | 1.0 | 0.770 |
| hybrid | 0.182 | 0.182 | 0.194 | 0.857 | 0.543 | 0.718 | 1.0 | 0.853 |

Velocity-band hit rates (primary detector):

- fast: 1730 alerts, hit rate 0.439
- medium: 6397 alerts, hit rate 0.133
- slow: 953 alerts, hit rate 0.046

## Revenue-at-risk estimate (test period, primary detector)

- Unique incidents flagged: 3,547 from 9,080 alerts
- Estimated value missed to date: INR 4,000,869
- Estimated recoverable over next 7 days (recovery rate 0.5): INR 3,576,746
- Inspection effort: 454 staff-hours (INR 68,100)
- Estimates from expected demand and stated assumptions; not measured or recovered revenue.
