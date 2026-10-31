"""Time-boxed Count Budget Optimizer — advisory labor plan (ops-only).

Builds a feasible store-day inspection plan under a minute budget. Never
rewrites Top-20 / official_score_dev / LightGBM. No aisle coordinates in the
TalentAP pack → minutes are fixed per SKU + travel pad (stated honestly).
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

POLICY_VERSION_DEFAULT = "count-budget-1"


def count_budget_cfg(cfg: dict | None) -> dict[str, Any]:
    innov = (cfg or {}).get("innovations") or {}
    return dict(innov.get("count_budget") or {})


def count_budget_enabled(cfg: dict | None) -> bool:
    c = count_budget_cfg(cfg)
    if not bool(c.get("enabled", False)):
        return False
    if bool(c.get("affects_ranking", False)) or bool(c.get("affects_submission", False)):
        return False
    return True


def _row_get(row: pd.Series | dict[str, Any], key: str, default=None):
    if isinstance(row, pd.Series):
        return row[key] if key in row.index else default
    return row.get(key, default)


def minutes_per_check(cfg: dict | None = None) -> float:
    c = count_budget_cfg(cfg)
    return float(c.get("minutes_per_sku", 3.0)) + float(c.get("travel_pad_minutes", 0.5))


def trust_decay_factor(
    days_since_audit: float | None,
    *,
    half_life_days: float = 7.0,
) -> float:
    """Higher when never audited or last check was long ago (more worth counting)."""
    if days_since_audit is None or not np.isfinite(days_since_audit):
        return 1.0
    d = max(0.0, float(days_since_audit))
    hl = max(0.5, float(half_life_days))
    # Never-audited ≈ 1.0; audited today ≈ ~0.5; grows back toward 1.0
    return float(1.0 - 0.5 * np.exp(-d / hl))


def days_since_last_audit(
    audits: pd.DataFrame | None,
    store_id: str,
    sku_id: str,
    *,
    as_of: pd.Timestamp | str,
) -> float | None:
    if audits is None or len(audits) == 0:
        return None
    a = audits
    mask = (a["store_id"].astype(str) == str(store_id)) & (a["sku_id"].astype(str) == str(sku_id))
    sub = a.loc[mask]
    if sub.empty:
        return None
    if "alert_date" in sub.columns:
        dts = pd.to_datetime(sub["alert_date"], errors="coerce")
    elif "created_at" in sub.columns:
        dts = pd.to_datetime(sub["created_at"], errors="coerce")
    else:
        return None
    dts = dts.dropna()
    if dts.empty:
        return None
    as_of_ts = pd.Timestamp(as_of).normalize()
    last = pd.Timestamp(dts.max()).normalize()
    return float((as_of_ts - last).days)


def candidate_value_rupees(row: pd.Series | dict[str, Any]) -> float:
    for key in ("recoverable_next_h", "est_value_missed", "value_missed_to_date"):
        v = pd.to_numeric(_row_get(row, key), errors="coerce")
        if pd.notna(v) and float(v) > 0:
            return float(v)
    on_hand = pd.to_numeric(_row_get(row, "on_hand"), errors="coerce")
    price = pd.to_numeric(_row_get(row, "unit_price"), errors="coerce")
    if pd.notna(on_hand) and pd.notna(price):
        return max(0.0, float(on_hand) * float(price))
    return 0.0


def candidate_priority_score(
    row: pd.Series | dict[str, Any],
    *,
    days_since: float | None,
    cfg: dict | None = None,
) -> float:
    c = count_budget_cfg(cfg)
    risk = pd.to_numeric(_row_get(row, "risk_score", _row_get(row, "score")), errors="coerce")
    risk_n = float(risk) / 100.0 if pd.notna(risk) else 0.0
    risk_n = float(np.clip(risk_n, 0.0, 1.5))
    value = candidate_value_rupees(row)
    value_n = float(np.log1p(max(0.0, value)))
    trust = trust_decay_factor(
        days_since,
        half_life_days=float(c.get("trust_half_life_days", 7)),
    )
    return float(risk_n * (1.0 + value_n) * trust)


def build_store_day_plan(
    alerts: pd.DataFrame,
    *,
    store_id: str,
    day: pd.Timestamp | str,
    budget_minutes: float,
    audits: pd.DataFrame | None = None,
    cfg: dict | None = None,
) -> dict[str, Any]:
    """Return ordered plan for one store-day. Advisory only."""
    c = count_budget_cfg(cfg)
    day_ts = pd.Timestamp(day).normalize()
    minutes_each = minutes_per_check(cfg)
    count_now_n = int(c.get("count_now_ranks", 5))
    policy_version = str(c.get("policy_version") or POLICY_VERSION_DEFAULT)

    min_b = float(c.get("min_budget_minutes", 15))
    max_b = float(c.get("max_budget_minutes", 180))
    budget = float(np.clip(float(budget_minutes), min_b, max_b))

    empty = {
        "day": day_ts.strftime("%Y-%m-%d"),
        "store_id": str(store_id),
        "budget_minutes": budget,
        "minutes_per_check": minutes_each,
        "count_now_ranks": count_now_n,
        "policy_version": policy_version,
        "included": [],
        "excluded": [],
        "minutes_used": 0.0,
        "minutes_overrun": 0.0,
        "n_candidates": 0,
        "n_included": 0,
        "n_count_now_included": 0,
        "count_now_coverage": None,
        "honesty_note": (
            "Fixed minutes/SKU + travel pad — no aisle coordinates in pack; not a walking-route optimizer."
        ),
        "affects_ranking": False,
        "affects_submission": False,
    }

    if alerts is None or len(alerts) == 0:
        return empty

    df = alerts.copy()
    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    df = df[(df["date"] == day_ts) & (df["store_id"].astype(str) == str(store_id))]
    if df.empty:
        return empty

    rows: list[dict[str, Any]] = []
    for _, r in df.iterrows():
        rank = pd.to_numeric(r.get("rank"), errors="coerce")
        days = days_since_last_audit(
            audits, str(r["store_id"]), str(r["sku_id"]), as_of=day_ts
        )
        score = candidate_priority_score(r, days_since=days, cfg=cfg)
        is_count_now = bool(pd.notna(rank) and int(rank) <= count_now_n)
        lane = str(r.get("confidence_lane", r.get("lane", "")) or "").lower()
        if lane == "count_now":
            is_count_now = True
        rows.append(
            {
                "store_id": str(r["store_id"]),
                "sku_id": str(r["sku_id"]),
                "product_name": str(r.get("product_name") or ""),
                "rank": int(rank) if pd.notna(rank) else None,
                "risk_score": float(r["risk_score"]) if pd.notna(r.get("risk_score")) else None,
                "value_rupees": round(candidate_value_rupees(r), 2),
                "days_since_audit": days,
                "trust_factor": round(
                    trust_decay_factor(days, half_life_days=float(c.get("trust_half_life_days", 7))),
                    4,
                ),
                "priority_score": round(score, 6),
                "minutes": minutes_each,
                "is_count_now": is_count_now,
                "score_density": round(score / max(minutes_each, 0.01), 6),
            }
        )

    # Must-include first (by rank), then greedy by score density among remainder
    must = sorted([x for x in rows if x["is_count_now"]], key=lambda x: (x["rank"] is None, x["rank"] or 999))
    rest = sorted(
        [x for x in rows if not x["is_count_now"]],
        key=lambda x: (-x["score_density"], x["rank"] is None, x["rank"] or 999),
    )

    included: list[dict[str, Any]] = []
    excluded: list[dict[str, Any]] = []
    used = 0.0
    overrun = 0.0
    plan_order = 0

    for item in must:
        plan_order += 1
        entry = {
            **item,
            "plan_order": plan_order,
            "included": True,
            "reason": f"Must-include count-now Top-{count_now_n}",
        }
        used += minutes_each
        if used > budget:
            overrun = used - budget
            entry["reason"] += f" (budget overrun +{overrun:.1f}m)"
        included.append(entry)

    for item in rest:
        if used + minutes_each <= budget + 1e-9:
            plan_order += 1
            used += minutes_each
            included.append(
                {
                    **item,
                    "plan_order": plan_order,
                    "included": True,
                    "reason": "Selected — best remaining score density under budget",
                }
            )
        else:
            excluded.append(
                {
                    **item,
                    "plan_order": None,
                    "included": False,
                    "reason": "Excluded — would exceed budget_minutes",
                }
            )

    n_count_now = sum(1 for x in rows if x["is_count_now"])
    n_count_now_in = sum(1 for x in included if x["is_count_now"])
    coverage = (float(n_count_now_in) / float(n_count_now)) if n_count_now else None

    return {
        "day": day_ts.strftime("%Y-%m-%d"),
        "store_id": str(store_id),
        "budget_minutes": budget,
        "minutes_per_check": minutes_each,
        "count_now_ranks": count_now_n,
        "policy_version": policy_version,
        "included": included,
        "excluded": excluded,
        "minutes_used": round(used, 2),
        "minutes_overrun": round(overrun, 2),
        "n_candidates": len(rows),
        "n_included": len(included),
        "n_count_now_included": n_count_now_in,
        "count_now_coverage": None if coverage is None else round(coverage, 4),
        "honesty_note": empty["honesty_note"],
        "affects_ranking": False,
        "affects_submission": False,
    }


def plan_to_dataframe(plan: dict[str, Any]) -> pd.DataFrame:
    rows = list(plan.get("included") or []) + list(plan.get("excluded") or [])
    if not rows:
        return pd.DataFrame()
    return pd.DataFrame(rows)


def planned_vs_done(
    plan: dict[str, Any],
    audits: pd.DataFrame | None,
) -> dict[str, Any]:
    """Ops coverage: share of planned SKUs that got a same-day inspection."""
    included = plan.get("included") or []
    planned_skus = {str(x["sku_id"]) for x in included}
    day = str(plan.get("day") or "")
    store_id = str(plan.get("store_id") or "")
    out: dict[str, Any] = {
        "available": False,
        "n_planned": len(planned_skus),
        "n_done": 0,
        "n_planned_and_done": 0,
        "coverage": None,
        "count_now_planned": sum(1 for x in included if x.get("is_count_now")),
        "count_now_done": 0,
        "count_now_done_coverage": None,
        "note": "Same-day audits vs plan — ops only, not evaluate.py.",
    }
    if not planned_skus or audits is None or len(audits) == 0:
        return out
    a = audits.copy()
    if "alert_date" not in a.columns:
        return out
    a["_d"] = pd.to_datetime(a["alert_date"], errors="coerce").dt.strftime("%Y-%m-%d")
    day_aud = a[(a["_d"] == day) & (a["store_id"].astype(str) == store_id)]
    done_skus = set(day_aud["sku_id"].astype(str)) if len(day_aud) else set()
    hit = planned_skus & done_skus
    count_now_skus = {str(x["sku_id"]) for x in included if x.get("is_count_now")}
    cn_hit = count_now_skus & done_skus
    out["available"] = True
    out["n_done"] = len(done_skus)
    out["n_planned_and_done"] = len(hit)
    out["coverage"] = round(len(hit) / len(planned_skus), 4) if planned_skus else None
    out["count_now_done"] = len(cn_hit)
    out["count_now_done_coverage"] = (
        round(len(cn_hit) / len(count_now_skus), 4) if count_now_skus else None
    )
    return out
