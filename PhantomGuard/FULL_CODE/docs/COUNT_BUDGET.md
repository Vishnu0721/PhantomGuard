# Time-boxed Count Budget Optimizer

**Status:** Implemented (ops-only / advisory). Does **not** rewrite Top-20, LightGBM, or official P@20.

## Policy (B0)

Given `budget_minutes` for a **store-day**, produce an ordered inspection plan:

1. Score each Top-20 candidate by **risk × value × trust-decay** (time since last audit).  
2. Assign **fixed minutes per SKU** + a small **travel pad** (no aisle coordinates in the pack).  
3. **Always include** count-now Top-N (default 5) when present, even if that overruns budget slightly (flagged).  
4. Fill remaining minutes with a greedy score-density knapsack.  
5. Emit include/exclude reasons for every candidate.

### Non-claims

- Not a true walking-route optimizer (no floorplan / bay coordinates).  
- Does not drop or reorder the official scored Top-20 for submission.  
- Planned-vs-done is an ops coverage metric — not evaluate.py.

## Config

See `configs/real.yaml` → `innovations.count_budget`.

## Measure

Executive Overview + `scripts/measure_innovations.py` include planned-vs-done / count-now coverage when a plan is computed. Guardrail: `affects_ranking` / `affects_submission` must stay false.
