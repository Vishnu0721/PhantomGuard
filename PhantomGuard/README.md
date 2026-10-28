# PhantomGuard — R1 Phantom Stock-Out Detector

TalentAP Mega Hackathon 2026 · Retail. Ranks up to **20 shelf checks per store per day** where the system shows stock but sales have gone quiet (phantom stock-out / misplaced risk).

## What it does

- **Who uses it:** store managers and floor inspectors.
- **What they see:** a Streamlit dashboard with a daily priority list, SKU charts, inspection log, model comparison and a savings estimate.
- **What they submit:** `submission/R1_predictions.csv` for the official test window (2026-09-03 → 2026-09-30).

## How to run

Needs **Python 3.11**. On Windows, plain `python` may be 3.12 — use `py -3.11`.

```powershell
cd D:\R1\PhantomGuard\FULL_CODE
py -3.11 -m pip install -r requirements.txt
```

Put the TalentAP pack files in `FULL_CODE/data/raw/` (never edit them). Then:

```powershell
# Close other heavy apps first — plan for ~10+ GB free RAM
py -3.11 scripts/validate_data.py --config configs/real.yaml
py -3.11 scripts/run_pipeline.py --config configs/real.yaml
```

Refresh the committed submission file (repo root):

```powershell
Copy-Item runs\official\outputs\submission\R1_predictions.csv ..\submission\R1_predictions.csv -Force
```

Dashboard:

```powershell
py -3.11 -m streamlit run app/dashboard.py
```

Environment variables: see `FULL_CODE/.env.example` (copy to `FULL_CODE/.env`).

## How to run the tests

```powershell
cd D:\R1\PhantomGuard\FULL_CODE
py -3.11 -m pytest -q
```

## Architecture

```
README.md / .gitignore / LICENSE / submission/     ← zip root (TalentAP layout)
FULL_CODE/
  app/           Streamlit UI (views + components)
  src/           Core pipeline: load → panel → demand → features → score → rank → export
  scripts/       CLI entry points (validate, run_pipeline, export, official evaluator)
  configs/       real.yaml (official pack), synthetic*.yaml (tests only)
  db/schema.sql  SQLite table definitions (audit + optional users)
  tests/         pytest suite (tiny temp data; does not use data/raw)
  evaluate.py    Official TalentAP scorer (unchanged)
  data/raw/      Pack files on your machine (gitignored)
  runs/official/ Pipeline outputs (gitignored)
```

No separate HTTP API. The Streamlit process reads parquet/CSV written by the offline pipeline. Audit notes go to a local SQLite file.

## AI usage

- **In the product:** no LLM API, no agents, no MCP. Detection is statistical + LightGBM on engineered features.
- **While building:** Cursor / AI coding assistants were used for implementation and review.

## Pre-built and third-party code

- Written for this hackathon (PhantomGuard app + pipeline).
- **TalentAP R1 pack:** data under `data/raw/` and root `evaluate.py` (official; not modified).
- **Libraries:** see pinned `FULL_CODE/requirements.txt` (pandas, numpy, scikit-learn, lightgbm, streamlit, plotly, duckdb, pyarrow, scipy, PyYAML, pytest).

## Limitations — status

These were product/data constraints. Each is **mitigated in-app** (not ignored). Items that cannot be removed without organiser data or production infra stay labelled honestly.

| Topic | Status | What we did |
|---|---|---|
| High RAM on official ~8M rows | Mitigated | Pipeline RAM reminder; run with Streamlit stopped; aim ~10+ GB free. Chunked low-mem mode not default (stability). |
| Rank score ≠ probability | Resolved in UX | UI/footnotes say **rank / ordering**. Export `confidence` = rank÷100 for `evaluate.py` only — not calibrated P(phantom). |
| Revenue / savings are estimates | Resolved in UX | KPIs say “estimate”; recovery % shown; Physical Inspection confirmed ₹ separate from annual calculator. |
| Hidden test labels absent | Mitigated | `scripts/score_dev_window.py` + official `evaluate.py` on public `dev_truth.csv`. Organisers score hidden test. |
| Inspector PIN demo-only | Accepted (documented) | Demo gate by design; optional env passwords in `src/auth.py` if a fuller gate is needed. |
| Supervised = injections + public positives | Mitigated / honest | Public `dev_truth` positives when configured; injections as augmentation; metrics treated as optimistic vs hidden test. |
| Empty “synthetic cause” panel on official data | Resolved | Expander only shows when synthetic cause-check metrics exist. |
| Overview dual-axis / layout gaps | Resolved | Single-axis urgent chart; scrollable store list; tutorial banner removed. |

## Using the official dataset

Files belong in `FULL_CODE/data/raw/`. Config: `configs/real.yaml`. Dev-window self-check:

```powershell
py -3.11 scripts/score_dev_window.py --config configs/real.yaml
```

## Project layout (detail)

See folders under `FULL_CODE/` above. Do **not** commit pack data, `.db` files, `.pkl` models or `runs/`.
