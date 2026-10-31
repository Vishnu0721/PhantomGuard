# PhantomGuard — Complete Project Report

**Team / problem statement:** 107 · R1 — Phantom Stock-Out Detector  
**Product:** PhantomGuard · *Smarter Stores. Less Losses.*  
**Report status:** Architecture, results, VRU + Count Budget (ops-only, implemented).  
**Build note:** VRU V0–V4 (`docs/VRU.md`) and Count Budget B0–B3 (`docs/COUNT_BUDGET.md`) are live. Detection / official score unchanged.

---

## 1. Executive summary

PhantomGuard produces a daily **Top-20 shelf-check list** per store so associates can find **phantom inventory**: the system shows stock on hand while the sellable shelf is empty or unavailable. Lost sales and blocked replenishment follow if the record is never corrected.

The system combines:

1. A **locked ML detection engine** (pre-70 LightGBM booster + gated protect8 list surgery).  
2. A **Streamlit operations app** (queue, inspection, dual-count, cases, CSPI, adaptive advice, Model Evaluation).  
3. **Ops innovations** that do **not** rewrite Top-20:
   - **Verified Replenishment Unlock (VRU)** — implemented: clearance certificates gate adjustment + replenishment unlock stub.  
   - **Time-boxed Count Budget Optimizer** — implemented: advisory labor plan under a minute budget.

**Official public-dev Precision@20 (evaluate.py): `0.792054` (~79.2%).**  
`training.pre70_lock: true` — no blind retrain. Hidden test remains organiser-scored.

---

## 2. Problem statement

| Term | Meaning |
|---|---|
| Phantom stock-out | Recorded on-hand &gt; 0, but product is not available to sell (empty shelf, misplacement, unrecorded loss, bad receipt, etc.) |
| Why it hurts | Sales silence; replenishment often never fires because the file still shows stock |
| Challenge metric | Mean **Precision@20** per store-day via official `evaluate.py` |
| Hits | Truth types `phantom` / `misplaced` (`delisted` is a decoy) |

---

## 3. Dataset (TalentAP R1 pack)

| Asset | Role |
|---|---|
| `daily_sales_inventory.parquet` | Daily panel: `date`, `store_id`, `sku_id`, `units_sold`, `on_hand_eod`, `on_promo` |
| `store_master.csv` / `sku_master.csv` | Store & product attributes |
| `holiday_calendar.csv` / `promotion_calendar.csv` | Calendar / promo context |
| `dev_truth.csv` | Public-dev labels (self-check window) |
| Official `evaluate.py` | Unmodified scorer |

**Not in the pack:** goods receipts (PO/GRN), adjustments, returns, transfers, supplier/DC batch IDs, or historical physical counts as transactions.

**Implication:** Features such as “receipt” are **inferred** from stock jumps. Full ledger-style inventory reconstruction is **not** claimable. VRU and Count Budget are designed around **snapshots + inspections**, which the pack and app do support.

**Splits (config):** history → 2026-06-03; public-dev labels 2026-06-04 → 2026-09-02; submission/test window 2026-09-03 → 2026-09-30.

---

## 4. Architecture (as built)

```text
TalentAP pack (read-only)
        │
        ▼
 Panel build · demand model · feature engineering
        │
        ▼
 Detectors: rule · statistical · supervised (primary) · hybrid
        │
        ▼
 Ranking: Top-20 · strata · fill · protect8 score-fill (official)
        │
        ├──► submission CSV  ──► evaluate.py  ──► official_score_dev.json
        │
        └──► Streamlit ops app (does not rewrite locked Top-20 by default)
                 ├── Priority Queue / Executive Overview
                 ├── Physical Inspection · dual-count · adjustment proposals
                 ├── Cases · audits · adaptive chips · CSPI
                 ├── Model Evaluation · Savings (planning vs verified)
                 └── VRU certificates · Count-budget plans (both live, ops-only)
```

### 4.1 Detection & ranking

| Component | Role |
|---|---|
| Demand forecasting | Expected sales / surprise inputs |
| Feature engineering | Streaks, peers, frozen stock, inferred receipt, promo, etc. (leakage-safe) |
| Supervised primary | Pre-70 LightGBM booster (`models/shipped`, safe txt/JSON) |
| Rule / statistical | Baselines and diagnostics |
| Protect8 fill | Freeze Top-8 from prior list; refill ranks 9–20 by supervised score (KEEP promote) |
| Lock | `pre70_lock` blocks accidental full retrain / blind `score_dev` overwrite |

### 4.2 Operations app (roles: Administrator, Store Manager)

| Page | Purpose |
|---|---|
| Executive Overview | Store health, Top-5 count-now, innovation metrics |
| Daily Priority Queue | Top-20 with reasons / cause hints / adaptive advice |
| SKU Investigation | Deep dive on one store×SKU |
| Physical Inspection | Outcome, counts, dual-count, adjustment proposals |
| Chain Investigations (CSPI) | Multi-store silence board (ops-only) |
| Sales Opportunities | Value / opportunity framing |
| Model Evaluation | Public-dev P@20 and trust notes |
| Savings Calculator | Planning vs verified impact (do not mix) |
| User Administration | Users, roles, stores, approvals |

### 4.3 Governance already live

| Control | Behavior |
|---|---|
| Dual-count | High gap ₹ requires second counter or admin clear |
| Adjustment proposals | Confirmed counts → pending human approval; ERP stub only |
| Adaptive inspection | Inspect / defer / suppress chips — **does not** change Top-20 |
| CSPI | Chain hypotheses — **does not** change Top-20 |
| Auth | Argon2id, RBAC, optional email OTP, session lockout |

---

## 5. Official results (public-dev)

Window: **2026-06-04 → 2026-09-02** · `dev_truth.csv` · official `evaluate.py`.

| Metric | Value |
|---|---:|
| **Precision@20 (primary)** | **0.792054** |
| Pack baseline (approx.) | ~0.40 |
| vs baseline | ~+39.2 pp |
| Ceiling P@20 | 0.865596 |
| Share of ceiling | ~0.915 |
| Row recall | 0.809293 |
| Episode recall | 0.671897 |
| Hits | 18 740 / 23 156 positive rows |
| Store-days scored | 1 183 (2 missing) |
| P@5 / P@8 (local shortlist) | ~0.986 / ~0.979 |

### Score ladder (honesty)

| Checkpoint | P@20 | Notes |
|---|---:|---|
| Pack baseline | ~0.40 | Simple zero-run style |
| E0 / early ladder | ~0.43–0.44 | Pre–pre70 reference |
| Pre-protect8 official | 0.786855 | Prior locked list |
| **Official (current)** | **0.792054** | Protect8 KEEP promote |
| Oracle same-day swaps | ~0.7988 | Truth-guided bound — **not shippable** |
| Ceiling | ~0.866 | Not always 20 true phantoms/day |

**Confidence in CSV** = `risk_score / 100` for scorer ordering — **not** P(phantom).

**Leakage protocol:** injection labels for early stopping / selection; public labels not used to mark validation for those gates. Protect8 is score-only list surgery (no booster retrain).

Reproduce / refresh protect8 official (ops):  
`py -3.11 scripts/promote_protect8_official.py --config configs/real.yaml`

---

## 6. What we tried and rejected (precision)

Score-only experiments after protect8 that **failed KEEP vs 0.7921** (left off):

- Relative score blend, conditioned short-zero demote, feature / pairwise tail swaps, stage-2 fill ranker on injection  

Lesson: easy list surgery headroom is largely taken; past ~80% needs leakage-safe learning without destroying the pre-70 booster. **Official metric stays protected.**

---

## 7. Innovation A — Verified Replenishment Unlock (VRU)

### 7.1 Status

**Implemented (ops-only).** Extends dual-count + adjustment proposals into a first-class **Clearance Certificate**. See `docs/VRU.md`.

### 7.2 Industry problem

Detection alone does not fix the file. Stores and LP **refuse** ML auto-zero. Without a governed unlock, confirmed phantoms leave on-hand high and **replenishment stays blocked**.

### 7.3 What VRU does

```text
Top-20 alert (locked ML)
  → physical check (+ dual-count if high gap)
  → VRU policy gate
       fail → list missing evidence (no unlock)
       pass → Clearance Certificate
              → adjustment proposal + replenishment_eligible
              → ERP stub export packet (certificate id required)
```

**Hard rule:** raw risk score never authorizes correction or unlock.

### 7.4 Policy inputs (live)

- Confirmed inspection outcome + physical count  
- Dual-count cleared when gap ≥ threshold  
- Cause code required  
- Backroom-checked flag  
- Certificate TTL (48h); admin revoke audited  

### 7.5 Success metrics (ops — not P@20)

- % confirmed audits that earn a certificate  
- Issued / consumed / revoked counts (Executive Overview + `measure_innovations.py`)  
- Unlock packets in `erp_stub_log.jsonl`  
- Official P@20 unchanged  

### 7.6 Build phases

| Phase | Deliverable | Status |
|---|---|---|
| V0 | Config + `docs/VRU.md` | Done |
| V1 | `src/vru.py` + wire after dual-clear | Done |
| V2 | Inspection UI + certificate list + Overview KPIs | Done |
| V3 | Innovation metrics funnel | Done |
| V4 | Docs / ERP stub unlock packet | Done |

**Flags:** `innovations.vru.affects_ranking: false`, `affects_submission: false`.

---

## 8. Innovation B — Time-boxed Count Budget Optimizer

### 8.1 Status

**Implemented (ops-only / advisory).** See `docs/COUNT_BUDGET.md`.

### 8.2 Industry problem

Stores have **fixed minutes**, not infinite Top-20 capacity. Ranking by risk alone ignores time. Experts need a **feasible shift plan**.

### 8.3 What it does

Given `budget_minutes` for a store-day:

- Score candidates by risk × value × trust-decay (time since last audit)  
- Greedy knapsack under per-SKU time (+ travel pad)  
- **Always include** count-now Top-N (default 5) when present (may slightly overrun)  
- Output ordered plan with minutes and include/exclude reasons  

**Hard rule:** does not rewrite official Top-20 / submission by default.

### 8.4 Data honesty

No aisle coordinates in the pack → uses **fixed minutes per SKU**, not true walking routes. Stated in UI caption and plan `honesty_note`.

### 8.5 Success metrics (ops)

- Planned vs actually inspected (same-day audits)  
- Count-now coverage in plans  
- P@20 unchanged  

### 8.6 Build phases

| Phase | Deliverable | Status |
|---|---|---|
| B0 | Config + `docs/COUNT_BUDGET.md` | Done |
| B1 | `src/count_budget.py` + unit tests | Done |
| B2 | Priority Queue slider + CSV; Overview KPIs | Done |
| B3 | Planned-vs-done in innovation metrics | Done |

**Flags:** `innovations.count_budget.affects_ranking: false`, `affects_submission: false`.

---

## 9. How the two features fit together

```text
Count Budget Optimizer          Verified Replenishment Unlock
(what to count today)           (what unlocks the file after count)
        │                                    │
        ▼                                    ▼
  Feasible inspection set ──► dual-count / audit ──► certificate ──► replenishment eligible
```

Detection stays locked. Labor plan feeds inspections. VRU closes the **control** loop experts require.

**Shipped together:** Count Budget feeds the day’s walk; VRU governs unlock after the count.

---

## 10. Non-goals / rejected directions

| Idea | Why rejected / deferred |
|---|---|
| Another anomaly detector | Metric already strong; duplicates core product |
| Chatbot that only explains scores | Experts dismiss; you already have reasons |
| Full LLM counterfactual ledger | Pack has no GRN/adjust/return/transfer history |
| EGI (Phases 0–5) | Evidence pack + rule hypotheses + opt-in LLM (off) + measure script; no fake ledger (`docs/EGI.md`) |
| RFID / computer vision | Out of pack scope; capital-heavy |
| Blind retrain unlocking pre70 | Risks collapsing ~79% → ~44% ladder models |
| Auto write-off from ML score | LP / audit reject |

---

## 11. Reliability & locks

| Guard | Behavior |
|---|---|
| `pre70_lock` | Blocks full pipeline overwrite |
| Protect8 official | `score_dev_window --force` needs `--allow-rebuild-from-panel` |
| Innovation flags | CSPI / adaptive / VRU / count_budget never touch submission by default |
| Dual-count / adjustment self-approval | Same user cannot clear own high-value gate |
| Tests | Full suite expected green before demos |

---

## 12. How to run (operators)

```powershell
cd FULL_CODE
py -3.11 -m pip install -r requirements.txt
# Place TalentAP data in data/raw/ (never edit pack files)
py -3.11 scripts/fetch_shipped_models.py --config configs/real.yaml
py -3.11 scripts/run_pipeline.py --config configs/real.yaml --inference-only
# Dashboard
py -3.11 -m streamlit run app/dashboard.py
```

Official public-dev score lives in `runs/official/reports/official_score_dev.json` (snapshot: `docs/public_dev_score.json`).

---

## 13. Judge / website talking points

1. **Detect:** locked supervised engine, official public-dev P@20 **0.792054**.  
2. **Operate:** Top-20 queue, dual-count, cases, CSPI, adaptive advice.  
3. **Govern:** VRU — only dual-verified clearances unlock replenishment (stub).
4. **Allocate:** Count Budget — inspect what fits today’s labor minutes (advisory).
5. **Honest limits:** snapshot data (no GRN ledger); confidence is rank scale; hidden test is organiser-scored.

---

## 14. Document map

| Doc | Contents |
|---|---|
| `README.md` | Setup, structure, limits |
| `docs/DEV_SCORE.md` | Official metrics detail |
| `docs/WEBSITE_GUIDE.md` | Demo / website fields |
| `docs/public_dev_score.json` | Machine snapshot of public-dev score |
| **This report** | Full architecture + results + VRU + Count Budget (ops-only) |
| `docs/VRU.md` | VRU policy + non-claims |
| `docs/COUNT_BUDGET.md` | Count Budget policy + honesty note |

---

## 15. Changelog snapshot (results track)

| Event | Result |
|---|---|
| Pre-70 promote + lock | ~0.7869 official |
| Protect8 KEEP promote | **0.792054 official** |
| Relative / short-zero / swap / stage2 surgery | KILL vs protect8 — not shipped |
| Auth indentation / alerts confidence / score_dev protect8 guard | Reliability fixes |
| VRU V0–V4 | **Shipped ops-only** — certificates + unlock stub; P@20 untouched |
| Count Budget B0–B3 | **Shipped ops-only** — advisory plan + planned-vs-done; P@20 untouched |

---

*End of report. Keep `affects_ranking` / `affects_submission` false for VRU and count_budget under `pre70_lock`.*
