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

## Quick start (Windows PowerShell)

Needs Python 3.10 or newer (tested on 3.11). **Run every command from the `PhantomGuard` folder**, not from
`D:\R1`. `requirements.txt`, `scripts/` and `app/` all live there, so commands run from the parent folder fail
with "No such file or directory".

**Step 1 - go to the project folder**

```powershell
cd D:\R1\PhantomGuard
```

**Step 2 - install the packages (first time only)**

```powershell
python -m pip install -r requirements.txt
```

**Step 3 - build the data and run the model (first time only, about 1 minute)**

```powershell
python scripts/generate_synthetic.py      # 100 SKUs x 5 stores x 546 days -> data/synthetic/
python scripts/run_pipeline.py            # validate -> features -> train -> score -> evaluate -> export
```

Skip this step if `data/processed/` already holds the pipeline output. Re-run it only after changing the
code, the config or the data.

**Step 4 - open the dashboard**

```powershell
python -m streamlit run app/dashboard.py
```

The dashboard opens at <http://localhost:8501>. If it does not open by itself, paste that address into the
browser. Use the left menu to move between the six pages. Press `Ctrl+C` in the terminal to stop it.

If port 8501 is busy, run `python -m streamlit run app/dashboard.py --server.port 8502` and open
<http://localhost:8502>. If the dashboard says the pipeline output is missing, go back to Step 3.

**Optional - run the tests**

```powershell
python -m pytest -q                       # 46 tests pass; 1 skipped until evaluate.py is supplied
```

### Common problems

| Message | Fix |
|---|---|
| `Could not open requirements file` | You are in the wrong folder. Run `cd D:\R1\PhantomGuard` first |
| `'streamlit' is not recognized` | Use `python -m streamlit run app/dashboard.py` |
| `ModuleNotFoundError: No module named ...` | Repeat Step 2 |
| Dashboard shows no data | Repeat Step 3 |
| Red buttons or colours | **⋮** menu → Settings → Theme → choose "Custom Theme" |
| Old layout after an update | Stop the dashboard with `Ctrl+C` and start it again (Step 4) |

### Larger datasets (optional)

Larger benchmark (400 x 10, about 3 minutes, peak about 2.4 GB RAM):

```bash
python scripts/generate_synthetic.py --config configs/synthetic_medium.yaml
python scripts/run_pipeline.py --config configs/synthetic_medium.yaml
```

Full-size benchmark (800 x 25). `--full` writes to `data/synthetic_full/` and `runs/synthetic_full/`, so the
small dataset is never overwritten. Estimated peak is 11-13 GB RAM; it has not been run on the 16 GB
development machine yet, so no full-size results are reported.

```bash
python scripts/generate_synthetic.py --full
python scripts/run_pipeline.py --config configs/synthetic_full.yaml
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
| Training data | `src/injection.py`, `src/train_model.py` | Injects phantom episodes (sales -> 0, recorded stock frozen) into train/validation history; drops unreliable negatives (PU learning). `training.class_weight: auto` trains with and without rare-case weighting and keeps weighting only if validation AP (on injected episodes) improves by more than 0.002 |
| Ranking | `src/ranking.py` | Top 20 per store-day; ties broken by score desc, then estimated value desc, then SKU asc |
| Explanations | `src/explain.py`, `src/cause_analysis.py` | Reason codes with plain odds for the zero run under normal demand (e.g. "about 1 in 270,000"), caveats (slow mover, peers also low, declining demand, store-wide zeros), LightGBM contributions, possible-cause hints |
| Evaluation | `src/evaluation.py` | **Only module that reads hidden labels**, and only after predictions are exported. Adds a random baseline (expected precision = phantom share of candidates per store-day) and per-store results (`reports/per_store_test.csv`) |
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

**Dashboard layout.**
- **Sidebar:** a narrow strip of page icons on the left. Moving the mouse over it opens the full menu
  (pages, business date, dataset and model info) and pushes the page aside, so nothing is hidden. Moving
  away closes it again. The menu stays open while the date picker is in use. On screens narrower than 768 px,
  Streamlit's normal sidebar is used.
- **Logo:** `app/assets/logo.svg` is a shield with a shelf, a real item and a dashed "phantom" item. It is
  shown in the sidebar, and `logo.png` is the browser-tab icon.
- **Motion:** cards fade in when a page opens and lift slightly on hover. This is switched off when the
  system asks for reduced motion.
- **Labels:** the business date is shown in the sidebar, and the synthetic-data notice is in the sidebar
  and in the footnote of every page.

**Dashboard pages.** The app has six pages. Stores appear by name (e.g. "Indiranagar, Bengaluru"), causes use plain labels, and disclaimers sit in a footnote on each page:
- **Executive Overview:** KPIs, high-risk trend, stores, categories and possible causes. The detection card
  shows Precision@20 for the chosen detector, the zero-sales rule, random picks among shelf-check candidates,
  and the ceiling, plus median delay against the rule. A fixed run of zero-sales days is the weaker policy.
- **Daily Priority Queue:** a filter bar and a compact list ordered by rank score. Selecting a row opens a
  detail panel with the reasons, plus Investigate and Record check buttons. Downloads: a printable "Today's 20"
  list (HTML, one A4 page per store with barcode, stock, where to look and result boxes; print or save as PDF
  from the browser) and a CSV pick list. Chain-wide silences are listed once, off the shelf-check list.
- **SKU Investigation:** item master (brand, pack, MRP, barcode), sales vs expected vs recorded stock, peer stores, reasons, risk by detector.
- **Physical Inspection:** an optional PIN set via `.env`, a form and the audit log.
- **Model Evaluation:** detector comparison with the random baseline, ceiling, results by store, daily precision, demand model, rare-case weighting choice, feature importance, methods and limits.
- **Savings Calculator:** annual savings for a chain from editable inputs. One preset fills the inputs
  measured on the loaded (synthetic) run; the other reproduces the slide 7 example, whose inputs are
  placeholders. Every input shows where its value comes from. These are estimates, not observed savings.
  See "How the savings calculator works" below.

**A four-stop walk.** Open these pages in this order when showing the product:

1. **Daily Priority Queue.** Up to 20 shelf checks per store, ordered by rank score. The rank score is a
   0–100 ordering, not a probability and not a percent. An item that is quiet in other stores is not
   repeated on every store's list; it appears once under "Not a shelf check".
2. **SKU Investigation.** The chart compares sales, expected demand and recorded stock for the selected item.
3. **Physical Inspection.** Record what was on the shelf. After a count is saved, that item's confirmed gap
   is (system stock − counted units) × price. No count means no confirmed figure, and the figure is not
   added to the annual estimate.
4. **Savings Calculator.** The annual figure stays an estimate. The formula is on the page, and the word
   "recovered" is not used for it.

**How the savings calculator works.** It estimates the margin a chain stops losing in a year because
phantoms are flagged early, minus the staff cost of the daily checks. Only the days after the first flag
count as saved.

| Step | Formula | Measured preset (synthetic) |
|---|---|---:|
| 1. Phantom days a year | pairs × 365 × phantom share of days | 20,000 × 365 × 3.56% = 259,880 |
| 2. Episodes | phantom days ÷ average episode length | ÷ 11.2 = 23,204 |
| 3. Caught early | episodes × episodes caught (%) | × 70.3% = 16,312 |
| 4. Sales-days saved | caught × (length of caught episodes − flagged on day) | × (15.5 − 1.6) = 226,738 |
| 5. Margin on sales saved | sales-days × units per day × price × gross margin | × 2.26 × ₹141 × 25% = ₹1.81 Cr |
| 6. Checking cost | stores × 20 checks × 365 × minutes per check × hourly wage | 25 × 20 × 365 × 3 min × ₹150/h = ₹13.69 L |
| 7. **Net saving** | margin − checking cost | **₹1.67 Cr a year** |

- **Where the inputs come from:**
  - The phantom share, episode lengths, catch rate and flag day are measured on the synthetic test split
    (hybrid detector).
  - Units and price are the typical flagged item in the data.
  - The margin, minutes per check and wage are assumptions.
  - The chain size comes from the problem statement.
- **Slide 7 preset:** 3% phantoms, 21-day episodes, 60% caught, flagged on day 4, 1.5 units a day, ₹250 and
  2-minute checks give ₹99.72 L − ₹9.13 L = ₹90.60 L, matching slide 7.
- **Cross-check:** with the measured preset, the sales-days saved equal the benchmark's measured "phantom
  days after the first flag", scaled to 20,000 pairs and a full year.
- **On the page:**
  - Four cards: phantom days, caught early, margin protected, and net saving with how many times the
    checking cost it is.
  - A waterfall chart from margin to net saving.
  - A chart of net saving against the catch rate, with the break-even point (about 5% caught with the
    measured inputs).
  - The step table above, recomputed live.
  - Edited fields turn amber, and **Reset** restores the preset.
- **Limits:** the result is margin on sales that would otherwise be lost, not recovered or verified revenue.
  The checking cost assumes all 20 daily check slots are used in every store.

## Synthetic benchmark results (test split Apr-Jun 2026, top-20 per store-day)

These are **synthetic benchmark** numbers only. Full tables are in `reports/evaluation.md` and
`runs/synthetic_medium/reports/evaluation.md`.

**Medium synthetic set (400 SKUs x 10 stores, 3,659 ranged SKU-store series, 3.9% phantom rows).** P@20 is not capped by the candidate count here.

| Detector | P@20 | P@20 ceiling | PR-AUC | Median detection delay | Event recall (episodes of 3+ days) |
|---|---:|---:|---:|---:|---:|
| random (expected) | 0.161 | 0.692 | 0.161 | 1 day | 0.929 |
| rule baseline | 0.609 | 0.692 | 0.866 | 4 days | 0.918 |
| statistical | 0.653 | 0.692 | 0.954 | 1 day | 0.963 |
| supervised | 0.652 | 0.692 | 0.877 | 1 day | 0.966 |
| **hybrid (default)** | **0.654** | 0.692 | **0.957** | **1 day** | 0.968 |

An item quiet across other stores is left off every store's list, and a store that is silent that day is left off too. Precision, the ceiling and PR-AUC are measured on that shelf-check list.

- **Random baseline.** 0.161 is the expected precision of picking shelf-check candidates at random. Among all in-stock items the phantom share is 4.2%. Event recall stays close to the detectors' because long episodes get flagged eventually by chance, so use P@20, PR-AUC and delay to compare detectors.
- **Cross-store evidence.** On the statistical detector, Precision@20 is 0.653 with peer damping and this routing, and 0.647 when the peer factor is forced to 1 and those rows stay on the list. The lift is small. The supervised model was not retrained to chase it.
- **Rare-case weighting.** Auto mode chose `balanced`: hybrid validation AP rose from 0.922 to 0.934 on injected validation episodes.
- **By store (hybrid).** P@20 ranges from 0.289 (VJA105, ceiling 0.312) to 0.912 (CHN104, ceiling 0.948), and every store is within 0.06 of its own ceiling. A low score mostly means that store had few phantoms per day.

**Small default set (100 SKUs x 5 stores, 477 series, 2.8% phantom rows).** This is what the dashboard loads. Few phantoms fall on each store-day, so the detectors sit on the P@20 ceiling of 0.165 (rule 0.162, hybrid 0.164, random among shelf candidates 0.141). PR-AUC still separates them: random 0.135, rule 0.780, statistical 0.929, supervised 0.858 and hybrid 0.929. Cross-store evidence did not change Precision@20 here (0.164 with it, 0.163 without).

Hit rate by sales speed (medium set, hybrid): fast 0.755, medium 0.466, slow 0.375.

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
   about 0.16 on the medium set).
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
configs/      synthetic.yaml, synthetic_medium.yaml, synthetic_full.yaml, real_template.yaml
src/          pipeline modules (see table above)
scripts/      generate_synthetic, validate_data, run_pipeline, export_predictions, run_official_evaluator
app/          dashboard.py, views/ (six pages), components/ (incl. printable pick list), assets/ (logo)
tests/        pytest suite (tiny synthetic dataset built in a temp folder)
data/         synthetic/ (generated), processed/, app/audit.db
reports/      data_validation.md, evaluation.md, daily_precision_test.csv, injected_episodes.csv
outputs/      submission/predictions_for_evaluator.csv, predictions/, daily_alerts_example.csv
models/       demand_state.pkl, supervised.pkl, metadata.json
```
