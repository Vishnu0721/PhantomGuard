# PhantomGuard evaluation report

> **SYNTHETIC BENCHMARK.** All numbers below come from locally generated synthetic data. They are not official challenge results and must not be presented as real-world performance.

- Model version: `pg-20261013-141950`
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
| supervised | 0.360 | 0.359 | 0.367 | 0.974 | 1.000 | 1.000 | 0.0 | 0.703 |
| hybrid | 0.359 | 0.358 | 0.367 | 0.972 | 1.000 | 1.000 | 0.0 | 0.638 |

## Synthetic hidden-label test (test split, top-20 per store-day)

| Detector | P@20 | P@20 (/20) | P@20 ceiling | Recall@20 | Event recall | Event recall (reachable) | Median delay (d) | PR-AUC |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| rule | 0.160 | 0.154 | 0.164 | 0.904 | 0.580 | 0.777 | 1.0 | 0.753 |
| statistical | 0.163 | 0.157 | 0.164 | 0.921 | 0.703 | 0.942 | 1.0 | 0.928 |
| supervised | 0.163 | 0.157 | 0.164 | 0.919 | 0.710 | 0.951 | 1.0 | 0.877 |
| hybrid | 0.163 | 0.157 | 0.164 | 0.921 | 0.703 | 0.942 | 1.0 | 0.928 |

Velocity-band hit rates (primary detector):

- fast: 2760 alerts, hit rate 0.366
- medium: 5473 alerts, hit rate 0.076
- slow: 453 alerts, hit rate 0.000

## Revenue-at-risk estimate (test period, primary detector)

- Unique incidents flagged: 4,171 from 8,686 alerts
- Estimated value missed to date: INR 2,608,643
- Estimated recoverable over next 7 days (recovery rate 0.5): INR 5,122,513
- Inspection effort: 434 staff-hours (INR 65,145)
- Estimates from expected demand and stated assumptions; not measured or recovered revenue.
