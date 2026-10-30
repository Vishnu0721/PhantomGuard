"""Phase 2 — Prediction error analysis on public-dev truth only.

- False positives in ranks 9–20 (on Top-20 list, not in truth)
- True positives at ranks 21–40 (on scored candidates outside Top-20 when available)
"""
from __future__ import annotations

from typing import Any

import pandas as pd


def _truth_pos(truth: pd.DataFrame) -> set[tuple]:
    t = truth.copy()
    t["date"] = pd.to_datetime(t["date"])
    t["store_id"] = t["store_id"].astype(str)
    t["sku_id"] = t["sku_id"].astype(str)
    if "label_type" in t.columns:
        t = t[t["label_type"].astype(str).isin(["phantom", "misplaced"])]
    elif "is_phantom" in t.columns:
        t = t[t["is_phantom"].astype(int) == 1]
    return set(zip(t["date"], t["store_id"], t["sku_id"]))


def false_positives_ranks(
    alerts: pd.DataFrame,
    truth: pd.DataFrame,
    *,
    rank_lo: int = 9,
    rank_hi: int = 20,
) -> pd.DataFrame:
    pos = _truth_pos(truth)
    a = alerts.copy()
    a["date"] = pd.to_datetime(a["date"])
    a["store_id"] = a["store_id"].astype(str)
    a["sku_id"] = a["sku_id"].astype(str)
    a["rank"] = pd.to_numeric(a["rank"], errors="coerce")
    a = a[a["rank"].notna() & (a["rank"] >= rank_lo) & (a["rank"] <= rank_hi)]
    a["is_hit"] = [
        (d, s, k) in pos for d, s, k in zip(a["date"], a["store_id"], a["sku_id"])
    ]
    fp = a[~a["is_hit"]].copy()
    fp["error_type"] = "false_positive_in_tail"
    return fp


def missed_positives_outside_topk(
    candidates: pd.DataFrame | None,
    truth: pd.DataFrame,
    *,
    top_k: int = 20,
    rank_hi: int = 40,
    score_col: str = "risk_hybrid",
) -> pd.DataFrame:
    """True positives that would sit at ranks top_k+1 .. rank_hi if candidates are fully ranked.

    If candidates lack a global rank, compute dense rank by score within store-day.
    """
    if candidates is None or candidates.empty:
        return pd.DataFrame()
    pos = _truth_pos(truth)
    c = candidates.copy()
    c["date"] = pd.to_datetime(c["date"])
    c["store_id"] = c["store_id"].astype(str)
    c["sku_id"] = c["sku_id"].astype(str)
    if "rank" not in c.columns or c["rank"].isna().all():
        if score_col not in c.columns:
            # try common score columns
            for alt in ("risk_hybrid", "score_hybrid", "risk_supervised", "score"):
                if alt in c.columns:
                    score_col = alt
                    break
        if score_col not in c.columns:
            return pd.DataFrame()
        c["_score"] = pd.to_numeric(c[score_col], errors="coerce")
        c["rank"] = c.groupby(["date", "store_id"])["_score"].rank(
            ascending=False, method="first"
        )
    c["rank"] = pd.to_numeric(c["rank"], errors="coerce")
    c = c[c["rank"].notna() & (c["rank"] > top_k) & (c["rank"] <= rank_hi)]
    c["is_hit"] = [
        (d, s, k) in pos for d, s, k in zip(c["date"], c["store_id"], c["sku_id"])
    ]
    missed = c[c["is_hit"]].copy()
    missed["error_type"] = "true_positive_outside_top20"
    return missed


def reason_breakdown(fp: pd.DataFrame) -> pd.DataFrame:
    if fp is None or fp.empty:
        return pd.DataFrame(columns=["reason_key", "n", "share"])
    col = "reasons" if "reasons" in fp.columns else ("short_reason" if "short_reason" in fp.columns else None)
    if col is None:
        return pd.DataFrame([{"reason_key": "(no reason column)", "n": len(fp), "share": 1.0}])
    keys = fp[col].fillna("").astype(str).str.split(r"[|;]", regex=True).str[0].str.strip()
    keys = keys.where(keys.str.len() > 0, "(empty)")
    vc = keys.value_counts()
    out = vc.rename_axis("reason_key").reset_index(name="n")
    out["share"] = out["n"] / max(int(out["n"].sum()), 1)
    return out


def build_fp_analysis(
    alerts: pd.DataFrame,
    truth: pd.DataFrame,
    *,
    candidates: pd.DataFrame | None = None,
    start: str = "2026-06-04",
    end: str = "2026-09-02",
) -> tuple[pd.DataFrame, dict[str, Any]]:
    a = alerts.copy()
    a["date"] = pd.to_datetime(a["date"])
    a = a[(a["date"] >= pd.Timestamp(start)) & (a["date"] <= pd.Timestamp(end))]
    t = truth.copy()
    t["date"] = pd.to_datetime(t["date"])
    t = t[(t["date"] >= pd.Timestamp(start)) & (t["date"] <= pd.Timestamp(end))]

    fp = false_positives_ranks(a, t, rank_lo=9, rank_hi=20)
    missed = missed_positives_outside_topk(candidates, t, top_k=20, rank_hi=40)
    parts = [fp]
    if len(missed):
        # align columns loosely
        parts.append(missed)
    detail = pd.concat(parts, ignore_index=True, sort=False)
    reasons = reason_breakdown(fp)
    summary = {
        "n_false_positives_rank_9_20": int(len(fp)),
        "n_true_positives_rank_21_40": int(len(missed)),
        "top_fp_reasons": reasons.head(15).to_dict(orient="records"),
        "hint": (
            "Many FPs with peer/store-wide reasons → feature/quarantine issue; "
            "many missed TPs with high score outside Top-20 → ranking capacity / ordering issue."
        ),
    }
    return detail, summary
