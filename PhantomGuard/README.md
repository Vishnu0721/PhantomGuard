# PhantomGuard — R1: Phantom Stock-Out Detector

TalentAP Mega Hackathon 2026 · Retail.

PhantomGuard finds **phantom stock-outs**: the system still shows stock on hand, but the shelf is empty (lost, stolen, damaged, mis-received or misplaced). Sales go quiet and replenishment never fires. Every morning the system ranks, **per store**, exactly **20 SKUs** when enough candidates exist — with a rank score, plain-English reasons, a possible-cause hint and an estimated value at risk.

---

## What it does

| Audience | What they get |
|---|---|
| Store manager | A short daily shelf-check list (20 when possible), not a full inventory dump |
| Floor inspector | Sales-vs-stock chart, peer comparison, optional count entry and audit log |
| Judges / organisers | `submission/R1_predictions.csv` for 2026-09-03 → 2026-09-30, scored by official `evaluate.py` |

**Primary metric (official):** mean precision@20 per store-day (`hits / 20`). Positive truth types: `phantom`, `misplaced`. `delisted` is a decoy (not a hit). Pack baseline ≈ **0.40** on public dev.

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
py -3.11 -c "import numpy, pandas, streamlit, lightgbm; print('ok', lightgbm.__version__)"
```

Pinned versions are in `FULL_CODE/requirements.txt` (`lightgbm==4.7.0`). LightGBM is trained with `deterministic=True` and `force_col_wise=True`.

### 3. Place the official TalentAP data (required after every fresh clone)

**The official dataset is NOT in git.** TalentAP coding guidelines forbid committing pack
data / large files. `.gitignore` excludes `FULL_CODE/data/raw/*` on purpose. After cloning
you only have empty placeholders until you install the pack locally.

**Option A — helper script (preferred)**

```powershell
cd D:\R1\PhantomGuard\FULL_CODE
py -3.11 scripts/setup_official_data.py --src "C:\Users\<you>\Downloads\R1-dataset\R1_Phantom_StockOut_Detector"
```

**Option B — manual copy** — copy the pack’s `data/*` into `FULL_CODE/data/raw/` (**never edit them**).

Also keep official `evaluate.py` at `FULL_CODE/evaluate.py` (unchanged).

### 4. Run the pipeline

Close Streamlit and other heavy apps first. A **full train** needs roughly **10+ GB free RAM** and on the order of several minutes.

```powershell
py -3.11 scripts/validate_data.py --config configs/real.yaml
py -3.11 scripts/run_pipeline.py --config configs/real.yaml
```

Outputs land under `FULL_CODE/runs/official/` (gitignored). Trained pickles are also copied to `FULL_CODE/models/shipped/` for jury as-of reruns.

Refresh the zip-root submission file:

```powershell
Copy-Item runs\official\outputs\submission\R1_predictions.csv ..\submission\R1_predictions.csv -Force
```

### 4b. Jury / as-of inference-only rerun (fast)

After models are in `models/shipped/`, skip retraining:

```powershell
py -3.11 scripts/run_pipeline.py --config configs/real.yaml --inference-only
```

This loads the shipped demand + supervised artifacts and only rebuilds features / ranks / export. Re-ship after any intentional retrain:

```powershell
py -3.11 scripts/ship_models.py --config configs/real.yaml
```

### 5. Score the public-dev window (required for the write-up)

```powershell
py -3.11 scripts/score_dev_window.py --config configs/real.yaml
```

Writes:

- `runs/official/outputs/submission/R1_predictions_dev.csv`
- `runs/official/reports/official_score_dev.json` — precision@20, ceiling, recall, decoy share
- `runs/official/reports/dev_score.md` — baseline comparison, day-to-day overlap, fairness by format / city tier

### 6. Open the dashboard

```powershell
py -3.11 -m streamlit run app/dashboard.py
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
    ├── models/shipped/                Small trained pickles for --inference-only
    ├── evaluate.py                    Official TalentAP scorer (unchanged)
    ├── data/raw/                      Pack files on disk (gitignored)
    └── runs/official/                 Pipeline outputs (gitignored)
```

### Detectors

| Detector | Idea |
|---|---|
| `rule` | Zero-sales streak while stock is recorded |
| `statistical` | Negative-binomial “surprise”, damped when peers are also quiet |
| `supervised` | LightGBM on injected episodes (public labels only on **train** dates if any) |
| **`hybrid` (primary)** | Blend of statistical + supervised ranks |

**Ranking:** preferred top-20 uses shelf routing (chain-quiet / store-silent off the preferred list). Remaining slots are **filled** from those routed-off candidates so each store-day reaches 20 whenever enough eligible candidates exist (official scorer still divides short lists by 20).

### Dashboard (manager clarity)

| Page | Manager question answered |
|---|---|
| Executive Overview | What needs attention today? (action banner + KPIs + close-the-loop strip) |
| Daily Priority Queue | Which items to inspect? (short reason + next action; status / recent-check) |
| SKU Investigation | What evidence explains this alert? (plain summary above the chart) |
| Physical Inspection | What was verified and done? (outcome + action + follow-up + post-check signal) |
| Sales Opportunities | Where do sales lag expected demand? (hypotheses + soft Accept/Defer/Reject) |
| Model Evaluation | Public-dev Precision@20 vs ~0.40 baseline, ceiling share, file freshness |
| Savings Calculator | Tab 1 planning estimate · Tab 2 verified ₹ + post-check sales signals |

Rank score is an ordering, not a probability. ₹ on alerts are estimates, not confirmed hits. Pipeline / hybrid / submission export are unchanged. Sales Opportunities ranks panel expected vs actual with soft diagnosis rules (shelf / demand / data / loss); low sales do not prove price or demand without evidence. Manager decisions never auto-write stock or prices.

### Close the loop (ops workflow)

```
Detect → Investigate → Record finding → Take action → Verify outcome
  Queue     SKU page      Inspection        Inspection     Inspection + Savings→Verified
                          (outcome)         (action_taken) (sales vs expected · recurrence)
```

Verify labels (`Sales recovering?` / `Still quiet` / `Insufficient data` / `Recheck due`) are soft signals from the panel after an audit — they never claim the check “fixed” the issue. Missing sales stay missing (not zero).

### Six capabilities → where they live

| Capability | Industry ask (summary) | In this build |
|---|---|---|
| Data integration | Validated imports, freshness | Offline pack + sidebar/Overview/Model Eval **file-age** chips (not API sync) |
| Alert management | IDs, status, duplicates | `date\|store\|sku` key · To check / Inspected / Follow-up / Closed · recent-check chip |
| Investigation | Outcomes, evidence, history | Physical Inspection log (outcome, action, follow-up, done by) |
| Sales Opportunities | Evidence, approval, measure | Hypotheses + soft decisions + post-check strip after inspect |
| Model Evaluation | Time-based test, P@20 | Public-dev Precision@20 vs ~0.40 · leakage protocol · freshness ≠ drift |
| Financial reporting | Assumptions vs verified | Savings: Planning estimate vs Verified gap ₹ (+ soft post-check counts) |

### Leakage-safe public-dev protocol

- Features never read labels.
- Supervised early stopping and class-weight selection use **injection labels on the validation split only**.
- Public `dev_truth` positives are applied only on the **train** split. On the official TalentAP calendar they fall entirely in the val window, so they do **not** enter fitting or stopping — the published public-dev score is out-of-sample under this protocol.

---

## Submission file

Path: `submission/R1_predictions.csv`

| Column | Rule |
|---|---|
| `date` | `YYYY-MM-DD`, test window 2026-09-03 → 2026-09-30 |
| `store_id` / `sku_id` | As in the pack |
| `rank` | 1–20, unique within each (date, store) |
| `confidence` | **Required name** for `evaluate.py`. Value = `risk_score / 100` (**rank scale**, not a calibrated probability) |
| `reason` | One-line plain English |

Target: **exactly 20 rows** per (date, store) when candidates allow (25 × 28 × 20 = 14,000). No look-ahead: day *d* uses data through *d − 1* only.

### Public-dev numbers (official `evaluate.py` on `dev_truth.csv`)

Committed snapshot: [`FULL_CODE/docs/DEV_SCORE.md`](FULL_CODE/docs/DEV_SCORE.md). Live refresh: `runs/official/reports/dev_score.md` after `score_dev_window.py`.

| Metric | Value |
|---|---:|
| Precision@20 | **0.4346** |
| Pack baseline | ~0.40 |
| vs baseline | **+3.46 pp** |
| Share of ceiling | **0.502** |
| Row recall | 0.444 |
| Episode recall | 0.249 |
| Delisted-decoy flag share | 0.001 |
| Day-to-day Jaccard overlap | 68% |
| Test submission rows | **14,000** (25×28×20) |

Leakage protocol: public labels are not used for early stopping / class-weight on the val window (see DEV_SCORE.md).

---

## Day-to-day behaviour

Lists are rebuilt every morning from the latest eligible candidates. Preferred ranks favour local shelf issues; fill ranks may reintroduce chain-quiet or store-silent candidates when needed to reach 20. The pipeline records mean **Jaccard overlap** with the previous calendar day and the share of **new SKUs** (see Model Evaluation and `dev_score.md`). Sticky lists help a manager finish unfinished checks; rotation surfaces new suspects.

---

## Fairness (Responsibility)

`score_dev_window.py` breaks mean per-store precision@20 by **store format** and **city_tier** from `store_master.csv`. Use that table in the write-up; do not claim equal performance without those slices.

---

## AI usage

- **In the product:** no LLM APIs, agents or MCP. Detection is statistical features + LightGBM.
- **While building:** Cursor / AI coding assistants were used for implementation and review.

---

## Pre-built and third-party code

- Application code written for this hackathon (PhantomGuard pipeline + Streamlit app).
- **TalentAP R1 pack** data and **`evaluate.py`**: supplied by organisers; not modified.
- **Libraries** (pinned in `FULL_CODE/requirements.txt`): pandas, numpy, pyarrow, duckdb, scipy, scikit-learn, lightgbm, streamlit, plotly, PyYAML, pytest, packaging.
- **Shipped models** under `FULL_CODE/models/shipped/`: trained by this project for reproducible inference-only reruns (not third-party downloads).

---

## Limitations

| Topic | Status | Notes |
|---|---|---|
| Official panel needs substantial RAM | Mitigated | Full train ~10+ GB; prefer `--inference-only` for jury as-of reruns once models are shipped |
| Rank score ≠ probability | Documented | UI says ordering / rank; CSV `confidence` = rank÷100 for the scorer only |
| Revenue / savings are estimates | Documented | Applied to **all alerts**, not confirmed hits; recovery % and horizon are assumptions |
| Hidden test labels not shipped | By design | Use `score_dev_window.py` locally; organisers hold the hidden test |
| LightGBM bit-stability | Mitigated | `deterministic` + `force_col_wise` + pinned version; OS/compiler may still differ slightly |
| Inspector PIN | Demo only | Not production auth |
| Recorded stock ≠ shelf proof | By design | Every alert is a recommendation to check, never an automatic write-off |

---

## Design rules we keep

- Missing sales stay **missing** (never forced to zero).
- Scores are for **ranking**, not calibrated probabilities.
- No automatic stock movement or write-off.
- No automatic retrain from audit outcomes.
- Official pack files under `data/raw/` are never edited.
- Pack data, run outputs and local DBs stay gitignored; **shipped** model pickles are the exception for jury reproducibility.

---

## Common problems

| Symptom | Fix |
|---|---|
| Clone shows no / “synthetic” data | Pack is **not in git**. Run `setup_official_data.py`, then `run_pipeline.py`. |
| Short submission (< 14,000 rows) | Ensure `ranking.fill_short_lists: true`, re-run pipeline, then copy CSV |
| `ModuleNotFoundError: numpy` | Use `py -3.11`, not plain `python` |
| Dashboard shows no data | Install pack → run pipeline → then Streamlit |
| Out of memory on full train | Close Streamlit; or use `--inference-only` with shipped models |
| Missing shipped models | Full train once, or `scripts/ship_models.py` |

---

## License

MIT — see `LICENSE`.
