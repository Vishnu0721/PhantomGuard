# PhantomGuard — R1: Phantom Stock-Out Detector

TalentAP Mega Hackathon 2026 · Retail.

PhantomGuard finds **phantom stock-outs**: the system still shows stock on hand, but the shelf is empty (lost, stolen, damaged, mis-received or misplaced). Sales go quiet and replenishment never fires. Every morning the system ranks, **per store**, up to **20 SKUs** worth a physical check — with a rank score, plain-English reasons, a possible-cause hint and an estimated value at risk.

---

## What it does

| Audience | What they get |
|---|---|
| Store manager | A short daily shelf-check list (≤ 20), not a full inventory dump |
| Floor inspector | Sales-vs-stock chart, peer comparison, optional count entry and audit log |
| Judges / organisers | `submission/R1_predictions.csv` for 2026-09-03 → 2026-09-30, scored by official `evaluate.py` |

**Primary metric (official):** mean precision@20 per store-day (`hits / 20`). Positive truth types: `phantom`, `misplaced`. `delisted` is a decoy (not a hit).

---

## How to run

**Requirements:** Python **3.11** (tested). On Windows, plain `python` is often 3.12 without packages — always use `py -3.11`.

### 1. Open the code folder

```powershell
cd D:\R1\PhantomGuard\FULL_CODE
```

### 2. Install dependencies (first time)

```powershell
py -3.11 -m pip install -r requirements.txt
py -3.11 -c "import numpy, pandas, streamlit; print('ok')"
```

Pinned versions are in `FULL_CODE/requirements.txt`.

### 3. Place the official TalentAP data

Copy the pack’s `data/*` files into `FULL_CODE/data/raw/` (**never edit them**). You need at least:

- `daily_sales_inventory.parquet`
- `store_master.csv`, `sku_master.csv`
- `promotion_calendar.csv`, `holiday_calendar.csv`
- `dev_truth.csv`, `dev_labels.csv` (public labels)

Also keep official `evaluate.py` at `FULL_CODE/evaluate.py` (unchanged).

### 4. Run the pipeline

Close Streamlit and other heavy apps first. Plan for roughly **10+ GB free RAM** (≈ 8M panel rows).

```powershell
py -3.11 scripts/validate_data.py --config configs/real.yaml
py -3.11 scripts/run_pipeline.py --config configs/real.yaml
```

Outputs land under `FULL_CODE/runs/official/` (gitignored).

Refresh the zip-root submission file:

```powershell
Copy-Item runs\official\outputs\submission\R1_predictions.csv ..\submission\R1_predictions.csv -Force
```

### 5. Open the dashboard

```powershell
py -3.11 -m streamlit run app/dashboard.py
```

Opens at <http://localhost:8501>. If the port is busy:

```powershell
py -3.11 -m streamlit run app/dashboard.py --server.port 8502
```

### Environment variables

Copy `FULL_CODE/.env.example` → `FULL_CODE/.env` (never commit `.env`):

| Variable | Purpose |
|---|---|
| `PHANTOMGUARD_CONFIG` | Default `configs/real.yaml` |
| `PHANTOMGUARD_INSPECTOR_PIN` | Optional PIN on Physical Inspection (demo gate only) |

---

## How to run the tests

```powershell
cd D:\R1\PhantomGuard\FULL_CODE
py -3.11 -m pytest -q
```

Tests build a **tiny temporary** synthetic set in a temp folder. They do **not** read `data/raw/` or the official pack.

---

## Architecture

```
PhantomGuard/                          ← zip root (TalentAP layout)
├── README.md
├── .gitignore
├── LICENSE
├── submission/
│   └── R1_predictions.csv             ← commit this
└── FULL_CODE/                         ← all application code
    ├── app/                           Streamlit UI (6 pages)
    ├── src/                           Offline ML / data pipeline
    ├── scripts/                       CLI entry points
    ├── configs/real.yaml              Official dataset config (default)
    ├── configs/synthetic*.yaml        Test / optional generator configs only
    ├── db/schema.sql                  SQLite schemas (audit + optional users)
    ├── tests/                         pytest
    ├── evaluate.py                    Official TalentAP scorer (unchanged)
    ├── data/raw/                      Pack files on disk (gitignored)
    └── runs/official/                 Pipeline outputs (gitignored)
```

### How the pieces connect

1. **`scripts/run_pipeline.py`** loads `data/raw/` via `configs/real.yaml`, builds features, trains/scores detectors, writes parquet under `runs/official/` and exports predictions.
2. **`app/dashboard.py`** (Streamlit) only **reads** those outputs — it does not retrain.
3. **Physical Inspection** appends rows to a local SQLite audit DB (`db/schema.sql`). Nothing auto-retrains from audits.
4. There is **no separate HTTP API / microservice**. One Streamlit process + one offline pipeline.

### Detectors

| Detector | Idea |
|---|---|
| `rule` | Zero-sales streak while stock is recorded |
| `statistical` | Negative-binomial “surprise”, damped when peers are also quiet |
| `supervised` | LightGBM on injected episodes + public `dev_truth` positives |
| **`hybrid` (primary)** | Blend of statistical + supervised ranks |

Demand model: statistical vs LightGBM Poisson; the better validation fit is kept (LightGBM on the official run). Ranking: top 20 per store-day; chain-wide / store-silent cases are kept off the shelf-check list.

### Dashboard pages

1. **Executive Overview** — today’s checks, urgent trend, stores by state, categories, cause hints  
2. **Daily Priority Queue** — ranked list, filters, printable pick list  
3. **SKU Investigation** — sales vs expected vs stock, peers, soft transfer draft (never auto-moves inventory)  
4. **Physical Inspection** — optional PIN, count entry, confirmed gap ₹, audit log  
5. **Model Evaluation** — manager vs technical views when labelled metrics exist  
6. **Savings Calculator** — annual estimate from editable assumptions; waterfall of margin → check cost → net  

---

## Submission file

Path: `submission/R1_predictions.csv`

| Column | Rule |
|---|---|
| `date` | `YYYY-MM-DD`, test window 2026-09-03 → 2026-09-30 |
| `store_id` / `sku_id` | As in the pack |
| `rank` | 1–20, unique within each (date, store) |
| `confidence` | 0–1 scale for `evaluate.py` (**scaled rank score**, not a calibrated probability) |
| `reason` | One-line plain English |

At most 20 rows per (date, store). No look-ahead: day *d* uses data through *d − 1* only (enforced in feature design).

### Local score on public labels (dev window)

Hidden test labels are **not** in the pack. Self-check with:

```powershell
cd D:\R1\PhantomGuard\FULL_CODE
py -3.11 scripts/score_dev_window.py --config configs/real.yaml
```

This exports 2026-06-04 → 2026-09-02 and runs official `evaluate.py` against `data/raw/dev_truth.csv`. Organisers score the hidden test separately.

---

## AI usage

- **In the product:** no LLM APIs, agents or MCP. Detection is statistical features + LightGBM.
- **While building:** Cursor / AI coding assistants were used for implementation and review.

---

## Pre-built and third-party code

- Application code written for this hackathon (PhantomGuard pipeline + Streamlit app).
- **TalentAP R1 pack** data and **`evaluate.py`**: supplied by organisers; not modified.
- **Libraries** (pinned in `FULL_CODE/requirements.txt`): pandas, numpy, pyarrow, duckdb, scipy, scikit-learn, lightgbm, streamlit, plotly, PyYAML, pytest, packaging.

---

## Limitations

| Topic | Status | Notes |
|---|---|---|
| Official panel needs substantial RAM | Mitigated | Stop Streamlit; `run_pipeline.py` prints a free-RAM reminder; aim ~10+ GB free |
| Rank score ≠ probability | Documented | UI says ordering / rank; export `confidence` = rank÷100 for the scorer only |
| Revenue / savings are estimates | Documented | Recovery %, wage and horizon are config assumptions; audit confirmed ₹ is separate |
| Hidden test labels not shipped | By design | Use `score_dev_window.py` locally; organisers hold the hidden test |
| Inspector PIN | Demo only | Not production auth; optional env passwords exist in `src/auth.py` |
| Supervised labels | Honest | Public `dev_truth` positives + injected episodes; treat metrics as optimistic vs hidden test |
| Recorded stock ≠ shelf proof | By design | Every alert is a recommendation to check, never an automatic write-off |

---

## Design rules we keep

- Missing sales stay **missing** (never forced to zero).
- Scores are for **ranking**, not calibrated probabilities.
- No automatic stock movement or write-off.
- No automatic retrain from audit outcomes.
- Official pack files under `data/raw/` are never edited.
- Pack data, models, `.db` files and `runs/` are gitignored and must not appear in the submission zip.

---

## Common problems

| Symptom | Fix |
|---|---|
| `ModuleNotFoundError: numpy` | Use `py -3.11`, not plain `python` (often 3.12) |
| `File does not exist: app/dashboard.py` | `cd` into `FULL_CODE` first |
| Dashboard shows no data | Finish `run_pipeline.py` successfully |
| Out of memory on pipeline | Close Streamlit / browsers; free RAM; retry |
| Port 8501 in use | `--server.port 8502` |

---

## License

MIT — see `LICENSE`.
