# PhantomGuard - Phantom Stock-Out Detection

PhantomGuard finds **phantom stock-outs**: the system says an item is in stock, but the shelf is empty, so
nothing sells and nothing gets reordered. Every morning it ranks, per store, the **20 SKUs most worth a
physical shelf check**. Each alert comes with a 0-100 risk score, plain-language reasons, a possible cause
and an estimate of the revenue at risk. A Streamlit dashboard and a SQLite audit log support the check
itself.

> **Data status.** The official challenge dataset and `evaluate.py` were not available while this was
> built. Everything here runs on a **synthetic generator** that mirrors the brief. All generated records
> are labelled synthetic, and every number quoted below is a **synthetic benchmark, not an official or
> real-world result**. To switch to the real files, see "Using the official dataset".

## Quick start

```bash
pip install -r requirements.txt
python scripts/generate_synthetic.py          # 100 SKUs x 5 stores x 546 days (add --full for 800 x 25)
python scripts/run_pipeline.py                # validate -> features -> train -> score -> evaluate -> export
streamlit run app/dashboard.py                # http://localhost:8501
python -m pytest -q                           # 33 tests (1 skipped until evaluate.py is supplied)
```

Optional larger benchmark (about 7 minutes):

```bash
python scripts/generate_synthetic.py --config configs/synthetic_medium.yaml
python scripts/run_pipeline.py --config configs/synthetic_medium.yaml
```

Other commands: `python scripts/validate_data.py`, `python scripts/export_predictions.py [--detector statistical]`,
`python scripts/run_official_evaluator.py`.

## How it works

| Step | Module | What it does |
|---|---|---|
| Load + map columns | `src/data_loader.py` | Config maps canonical names to source columns; refuses to treat hidden labels as training labels |
| Validate | `src/data_validation.py` | Duplicates, missing rows, negative stock, unknown ids -> `reports/data_validation.md` |
| Panel | `src/preprocessing.py` | Full daily grid. **Missing sales stay missing** (`sales_observed=False`), negative stock becomes invalid, receipts are only *inferred* |
| Expected demand | `src/demand_forecasting.py` | Statistical model (category weekday/month/promo/holiday factors x deseasonalised base) vs LightGBM Poisson; picks the one with lower validation deviance. **Frozen baseline**: during a zero streak, history features come from the streak's first day, so a phantom cannot drag its own expectation to zero |
| Features | `src/feature_engineering.py` | Zero streak, NB "surprise", units expected in streak, peer-store ratio (leave-one-out), store-wide zero share / closure, trend, days of cover, unchanged-stock days, delivery before streak, promo/holiday in streak |
| Detectors | `src/anomaly_detection.py` | **rule** (zero streak), **statistical** (-log10 P(zero run) under Negative Binomial, damped when peers also stop selling), **supervised** (LightGBM on injected episodes), **hybrid** (mean of statistical + supervised) |
| Training data | `src/injection.py`, `src/train_model.py` | Injects phantom episodes (sales -> 0, recorded stock frozen) into train/validation history; drops unreliable negatives (PU learning) |
| Ranking | `src/ranking.py` | Top 20 per store-day; ties broken by score desc, then estimated value desc, then SKU asc |
| Explanations | `src/explain.py`, `src/cause_analysis.py` | Reason codes, caveats (slow mover, peers also low, declining demand, store-wide zeros), LightGBM contributions, possible-cause hints |
| Evaluation | `src/evaluation.py` | **Only module that reads hidden labels**, and only after predictions are exported |
| Revenue | `src/revenue_estimation.py` | Value missed so far, recoverable value over the next 7 days, inspection cost; incidents de-duplicated |
| Audit | `src/audit_service.py` | SQLite log with 6 outcomes, audit precision, export of labels for a *reviewed* retraining run |

**Eligibility.** An item can be recommended only if:
- recorded stock is at least 1,
- the day's sales were observed,
- the store was not detected as closed,
- the item had at least one zero-sale day,
- there is enough history.

**Synthetic dataset.** `src/catalog.py` and `src/synthetic.py` build a retailer-style dataset (all rows `is_synthetic=1`):
- **Item master:** SKU codes like `DAI0007`, 13-digit barcodes starting 890 (with a check digit), fictional
  brands, 10 categories with subcategories, and real-looking pack sizes with matching MRPs and selling prices
  (e.g. "Godavari Dairy Toned Milk 500 ml", MRP 28).
- **Stores:** named localities in South and West Indian cities (e.g. `HYD101` Banjara Hills, Hyderabad), with
  state, city tier, format (Hypermarket, Supermarket, Neighbourhood) and floor area.
- **Assortment ranging:** smaller formats carry fewer items, while fast sellers are carried everywhere.
- **Simulation:** daily demand, deliveries, shrinkage, receiving errors, cycle counts and data-quality issues
  are simulated as before.

The brand names are made up and the data is not real.

**Dashboard pages.** The app has five pages. Stores appear by name (e.g. "Indiranagar, Bengaluru"), causes use plain labels, and disclaimers sit in a footnote on each page:
- **Executive Overview:** KPIs, high-risk trend, stores, categories and likely causes.
- **Daily Priority Queue:** a filter bar and a compact list. Selecting a row opens a detail panel with the
  reasons, plus Investigate and Record check buttons. A CSV pick list is available.
- **SKU Investigation:** item master (brand, pack, MRP, barcode), sales vs expected vs recorded stock, peer stores, reasons, risk by detector.
- **Physical Inspection:** an optional PIN set via `.env`, a form and the audit log.
- **Model Evaluation:** detector comparison, ceiling, daily precision, demand model, feature importance, methods and limits.

## Synthetic benchmark results (test split Apr-Jun 2026, top-20 per store-day)

These are **synthetic benchmark** numbers only. Full tables are in `reports/evaluation.md` and
`runs/synthetic_medium/reports/evaluation.md`.

**Medium synthetic set (400 SKUs x 10 stores, 3,659 ranged SKU-store series, 3.9% phantom rows).** P@20 is not capped by the candidate count here.

| Detector | P@20 | P@20 ceiling | PR-AUC | Median detection delay |
|---|---:|---:|---:|---:|
| rule baseline | 0.583 | 0.697 | 0.747 | 5 days |
| statistical | 0.654 | 0.697 | 0.948 | 1 day |
| supervised | 0.643 | 0.697 | 0.816 | 1 day |
| **hybrid (default)** | **0.651** | 0.697 | **0.948** | **1 day** |

**Small default set (100 SKUs x 5 stores, 477 series, 2.8% phantom rows).** Few phantoms fall on each store-day, so every detector reaches the P@20 ceiling of 0.164 (0.160 to 0.163). PR-AUC still separates them: rule 0.75, statistical 0.93, supervised 0.88 and hybrid 0.93.

Hit rate by sales speed (medium set, hybrid): fast 0.76, medium 0.49, slow 0.20. Slow movers remain hard.

## Using the official dataset

1. Put the supplied files in `data/raw/` and never edit them. Copy the official `evaluate.py`, unchanged, to the project root.
2. `copy configs\real_template.yaml configs\real.yaml`, then set:
   - the column names and paths,
   - `inventory_timing`,
   - the split dates,
   - `evaluation.official_evaluator_args` and the `export.columns` the evaluator expects.
3. Leave `labels.hidden_eval_path: null` unless you are allowed to read those labels for offline evaluation.
4. `python scripts/run_pipeline.py --config configs/real.yaml`, then
   `python scripts/run_official_evaluator.py --config configs/real.yaml`.
5. Set `PHANTOMGUARD_CONFIG=configs/real.yaml` in `.env` so the dashboard uses it.

Official results must be reported separately from the synthetic benchmarks above.

## Limitations

1. **No official data yet.** All performance numbers come from a simulator written for this project. Real
   phantoms, assortment changes and data quirks will differ, so expect lower numbers on real data.
2. **The official precision definition is unconfirmed.** Precision@20 is reported both as hits / alerts
   issued and as hits / 20 until `evaluate.py` confirms which one applies. The export columns are also
   configurable for the same reason.
3. **Supervised training labels are synthetic injections.** The model can learn injection artefacts, and
   unlabelled real phantoms appear as negatives. Unreliable negatives are filtered, but the model is still
   weaker than the statistical detector on real (simulated) phantoms.
4. **Choice of default detector.** Auto-selection on injected development episodes favours the supervised
   model, so `hybrid` was set as the default in the config. The synthetic hidden-label test was viewed while
   this was decided. The stated reason is the bias in the development check, but treat the synthetic
   test numbers as optimistic for that reason.
5. **Risk scores are not probabilities.** They are 0-100 ranking scores and have not been calibrated.
6. **Revenue figures are estimates.** They rely on expected demand and on assumptions in the config:
   recovery rate, horizon, inspection time and wage. "Value missed so far" grows with long zero streaks
   and can overstate losses for silent slow movers.
7. **Slow movers are hard.** A gap of a few days is normal for them, so detection there is weak (hit rate
   about 0.23).
8. **Only phantoms that cause zero-sale days are covered.** Partial phantoms, where some units are on the
   shelf, and misplaced items that still sell occasionally are mostly out of scope.
9. **Store closures are inferred.** They are detected from store-wide zero sales among fast movers.
   Partial outages may be missed.
10. **Recorded inventory does not prove availability.** Every alert is a recommendation to check, not a
    conclusion.
11. **The inspector PIN is a demo gate.** It is not production authentication.
12. **Retraining is manual.** Audit outcomes are exported for review; nothing retrains automatically.

## Project layout

```
configs/      synthetic.yaml, synthetic_medium.yaml, real_template.yaml
src/          pipeline modules (see table above)
scripts/      generate_synthetic, validate_data, run_pipeline, export_predictions, run_official_evaluator
app/          dashboard.py, views/ (pages A-E), components/
tests/        pytest suite (tiny synthetic dataset built in a temp folder)
data/         synthetic/ (generated), processed/, app/audit.db
reports/      data_validation.md, evaluation.md, daily_precision_test.csv, injected_episodes.csv
outputs/      submission/predictions_for_evaluator.csv, predictions/, daily_alerts_example.csv
models/       demand_state.pkl, supervised.pkl, metadata.json
```
