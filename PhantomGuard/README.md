# 107 · R1: Phantom Stock-Out Detector

Daily Top-20 shelf-check lists for phantom inventory (system shows stock, shelf is empty) — scored by official Precision@20.

**Product:** PhantomGuard · *Smarter Stores. Less Losses.*  
**Official public-dev P@20:** **0.792054** (pack baseline ≈ 0.40 · ceiling ≈ 0.866 · E0 reference ≈ 0.43 kept).  
Prior locked list was 0.786855; gated **protect8** score-fill promoted (+0.52 pp). `pre70_lock` still on (no blind retrain).  
**Full project report** (architecture, scores, planned VRU + Count Budget): [`FULL_CODE/docs/PROJECT_REPORT.md`](FULL_CODE/docs/PROJECT_REPORT.md).  
Also: [`FULL_CODE/docs/WEBSITE_GUIDE.md`](FULL_CODE/docs/WEBSITE_GUIDE.md) · [`FULL_CODE/docs/DEV_SCORE.md`](FULL_CODE/docs/DEV_SCORE.md).

---

## What it does

**Problem.** Retail systems often show units on hand while the shelf is empty or unavailable (lost, stolen, damaged, mis-received, misplaced). Sales go quiet and replenishment never fires — a **phantom stock-out**.

**Who uses it**

| Audience | What they see |
|---|---|
| Store manager | Daily Top-20 queue (Top-5 “count now”), inspections, cases, CSPI; scoped to assigned stores |
| Administrator | User/roles/stores; dual-count / adjustment approvals; Model Evaluation; optional email OTP |
| Organisers / judges | `submission/R1_predictions.csv` (2026-09-03 → 2026-09-30), scored by official `evaluate.py` |

**Roles:** Administrator and Store Manager only.  
**Hits:** truth types `phantom` / `misplaced`. `delisted` is a decoy (not a hit).  
Rank score is an **ordering**, not a probability. No automatic stock write-off.

---

## How to run

**Requirements:** Python **3.11** (on Windows use `py -3.11`).

### Setup

```powershell
cd FULL_CODE
py -3.11 -m pip install -r requirements.txt
```

### Where to put the data

The official TalentAP pack is **not in git**. Copy pack `data/*` into `FULL_CODE/data/raw/` (**never edit them**), or:

```powershell
py -3.11 scripts/setup_official_data.py --src "C:\Users\<you>\Downloads\R1-dataset\R1_Phantom_StockOut_Detector"
```

Keep official `evaluate.py` at `FULL_CODE/evaluate.py` (unchanged).

### Environment variables

Copy `FULL_CODE/.env.example` → `FULL_CODE/.env` (never commit `.env`). See the example file for the full list.

| Variable | Purpose |
|---|---|
| `PHANTOMGUARD_CONFIG` | Default `configs/real.yaml` |
| `PHANTOMGUARD_ADMIN_EMAIL` / `PHANTOMGUARD_ADMIN_PASSWORD` | Optional bootstrap admin |
| `PHANTOMGUARD_SMTP_*` / `PHANTOMGUARD_RESEND_API_KEY` / `PHANTOMGUARD_NOTEIFY_API_KEY` | Optional email OTP |

Leave mail vars unset to use password login only.

### One-line commands (reproduce submission)

```powershell
cd FULL_CODE
py -3.11 scripts/run_pipeline.py --config configs/real.yaml
Copy-Item runs\official\outputs\submission\R1_predictions.csv ..\submission\R1_predictions.csv -Force
```

**Inference-only** (after models are restored — weights are not in git):

```powershell
py -3.11 scripts/fetch_shipped_models.py --from-dir runs/official/models
py -3.11 scripts/run_pipeline.py --config configs/real.yaml --inference-only
```

Artifacts under `models/shipped/` are **LightGBM `.txt` + JSON** (no pickle). See `models/shipped/README.md`.

### Score public-dev + open the dashboard

```powershell
py -3.11 scripts/score_dev_window.py --config configs/real.yaml
py -3.11 -m streamlit run app/dashboard.py
```

Full train needs ~10+ GB free RAM; close Streamlit first if needed.

**Submission shape:** `submission/R1_predictions.csv` — columns `date,store_id,sku_id,rank,confidence,reason`; at most 20 rows per (date, store); day *d* uses data through *d−1* only. Target **14,000** rows when candidates allow.

---

## How to run the tests

```powershell
cd FULL_CODE
py -3.11 -m pytest -q
```

Tests use a tiny temporary synthetic set and do **not** need the official pack under `data/raw/`.

---

## Architecture

```
107_R1/                                ← zip / clone root
├── README.md                          ← this file
├── .gitignore
├── LICENSE
├── submission/
│   └── R1_predictions.csv
└── FULL_CODE/
    ├── app/                           Streamlit UI (RBAC)
    ├── src/                           pipeline, ranking, auth, ops
    ├── scripts/                       run_pipeline, score, fetch models
    ├── configs/real.yaml              official config
    ├── models/shipped/                JSON + schema (weights via fetch)
    ├── evaluate.py                    TalentAP scorer (unchanged)
    ├── .env.example
    ├── data/raw/                      pack on disk (gitignored)
    ├── runs/                          outputs (gitignored)
    ├── docs/
    └── tests/
```

**Flow:** pack data → panel / demand / supervised → Top-20 rank + reasons → Streamlit ops (queue → inspect → dual-count).

| Detector | Role |
|---|---|
| `rule` / `statistical` | Baselines (streak / NegBin surprise) |
| **`supervised` (primary)** | Locked pre-70 LightGBM booster (`pre70_lock`) |
| `hybrid` | Available blend; not the locked primary |

Dashboard pages: Executive Overview, Daily Priority Queue, Chain Investigations, SKU Investigation, Physical Inspection, Sales Opportunities, Model Evaluation, Savings Calculator, User Administration.

---

## AI usage

- **In the product:** no LLM APIs, agents, or MCP. Detection is statistical features + LightGBM.
- **While building:** Cursor / AI coding assistants were used for implementation and review.

---

## Pre-built and third-party code

- **Written for this hackathon:** PhantomGuard pipeline, Streamlit app, auth/ops (`FULL_CODE/`).
- **Organiser-supplied (not modified):** TalentAP R1 pack data and `evaluate.py`.
- **Libraries** (pinned in `FULL_CODE/requirements.txt`): pandas, numpy, pyarrow, duckdb, scipy, scikit-learn, lightgbm, streamlit, plotly, PyYAML, pytest, packaging, argon2-cffi — each under its own licence.
- **Model weights:** not committed. Restore with `scripts/fetch_shipped_models.py` (LightGBM text + JSON). No pickle in the submission tree.

---

## Limitations

| Topic | Notes / next |
|---|---|
| RAM | Full train ~10+ GB; prefer `--inference-only` after fetch |
| Public-dev ≠ hidden test | Official public-dev P@20 ~79.2%; organisers score hidden test |
| Confidence | CSV `confidence` = rank÷100 for the scorer — **not** P(phantom) |
| Revenue / savings | Planning estimates vs verified impact from inspections |
| Weights after clone | Must run `fetch_shipped_models.py` (or full train + `ship_models.py`) |
| Auth | Email OTP optional; recorded stock ≠ shelf proof — every alert is a check recommendation |

**Would do next:** keep Top-5 as the floor SLA; only promote lifts that beat official 0.7921 under injection-safe selection; never blind-overwrite `models/shipped` from synth/pytest.
