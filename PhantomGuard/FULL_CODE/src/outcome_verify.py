"""Phase C — verify outcome after inspection (panel evidence only).

Answers soft questions: did observed sales pick up vs expected? Did the SKU
reappear on the top-20 list after a confirmed phantom?

Never claims the inspection «fixed» the problem. Missing sales are not treated as zero.
Does not change ranking, training, or submission.
"""
from __future__ import annotations

from typing import Any, Mapping

import numpy as np
import pandas as pd

from .audit_service import CONFIRMED

# Post-audit sales window (calendar days after alert_date, exclusive of alert_date).
POST_CHECK_DAYS = 7
# Recurrence: top-20 again within this many days after a confirmed-phantom audit.
RECURRENCE_DAYS = 14

MIN_OBSERVED_DAYS = 2
MIN_EXPECTED_WINDOW = 2.0
RECOVER_RATIO = 0.70          # actual ≥ 70% of expected on observed days → recovering?
STILL_QUIET_RATIO = 0.50      # actual < 50% of expected → still quiet
MISSING_SHARE = 0.5

LABEL_RECOVERING = "Sales recovering?"
LABEL_QUIET = "Still quiet"
LABEL_INSUFFICIENT = "Insufficient data"
LABEL_RECHECK = "Recheck due"

LABELS = (LABEL_RECOVERING, LABEL_QUIET, LABEL_INSUFFICIENT, LABEL_RECHECK)


def _f(v, default=np.nan) -> float:
    if v is None or (isinstance(v, float) and np.isnan(v)):
        return default
    try:
        x = float(v)
        return default if np.isnan(x) else x
    except (TypeError, ValueError):
        return default


def _truthy(v) -> bool:
    if v is None or (isinstance(v, float) and np.isnan(v)):
        return False
    try:
        return bool(int(v))
    except (TypeError, ValueError):
        return bool(v)


def label_post_check(
    *,
    actual_units: float,
    expected_units: float,
    n_days: int,
    n_observed: int,
    n_missing: int,
    follow_up_needed: bool = False,
    recurred: bool = False,
) -> dict[str, str]:
    """Map post-window evidence → one soft label + evidence note."""
    actual = _f(actual_units, 0.0)
    expected = _f(expected_units, 0.0)
    n_days = int(n_days or 0)
    n_observed = int(n_observed or 0)
    n_missing = int(n_missing or 0)
    missing_share = (n_missing / n_days) if n_days else 1.0

    if follow_up_needed or recurred:
        why = []
        if follow_up_needed:
            why.append("inspection flagged follow-up")
        if recurred:
            why.append("SKU reappeared on the daily top-20 after a confirmed phantom")
        return {
            "label": LABEL_RECHECK,
            "evidence": "; ".join(why) + ".",
            "hypothesis_note": "Recheck due is an ops signal, not proof that the shelf is empty again.",
        }

    if n_days == 0 or n_observed < MIN_OBSERVED_DAYS or missing_share >= MISSING_SHARE:
        return {
            "label": LABEL_INSUFFICIENT,
            "evidence": (
                f"{n_observed} of {n_days} post-check days have observed sales "
                f"({n_missing} missing)."
            ),
            "hypothesis_note": "Missing sales are not treated as zero — wait for reporting before judging recovery.",
        }

    if expected < MIN_EXPECTED_WINDOW:
        return {
            "label": LABEL_INSUFFICIENT,
            "evidence": f"Expected only {expected:.1f} units over the post-check window — too little to judge.",
            "hypothesis_note": "Low expected demand is not proof of recovery or failure.",
        }

    if actual >= RECOVER_RATIO * expected:
        return {
            "label": LABEL_RECOVERING,
            "evidence": (
                f"Sold {actual:.0f} vs {expected:.0f} expected on observed days "
                f"(≥ {RECOVER_RATIO:.0%} of expected)."
            ),
            "hypothesis_note": "Sales recovering? is a soft signal only — not proof the inspection fixed the issue.",
        }

    if actual < STILL_QUIET_RATIO * expected:
        return {
            "label": LABEL_QUIET,
            "evidence": (
                f"Sold {actual:.0f} vs {expected:.0f} expected on observed days "
                f"(< {STILL_QUIET_RATIO:.0%} of expected)."
            ),
            "hypothesis_note": "Still quiet does not prove a phantom remains — confirm on the shelf if follow-up is open.",
        }

    # In between recover and quiet thresholds — treat as insufficient to call either way.
    return {
        "label": LABEL_INSUFFICIENT,
        "evidence": f"Sold {actual:.0f} vs {expected:.0f} expected — between quiet and recovering thresholds.",
        "hypothesis_note": "Ambiguous post-check pattern; do not treat as fixed or failed.",
    }


def find_recurrences(
    audits: pd.DataFrame,
    alerts: pd.DataFrame,
    *,
    within_days: int = RECURRENCE_DAYS,
    as_of=None,
) -> pd.DataFrame:
    """Confirmed-phantom audits whose store×SKU appears again on the alert list within M days.

    Uses alerts only (top-20 lists) — not a new detector. Empty frame when nothing matches.
    """
    cols = ["store_id", "sku_id", "audit_alert_date", "outcome", "recur_date", "days_after", "product_name"]
    if audits is None or alerts is None or len(audits) == 0 or len(alerts) == 0:
        return pd.DataFrame(columns=cols)

    a = audits.copy()
    a["store_id"] = a["store_id"].astype(str)
    a["sku_id"] = a["sku_id"].astype(str)
    a["alert_date"] = pd.to_datetime(a["alert_date"]).dt.normalize()
    conf = a[a["outcome"].isin(CONFIRMED)].copy()
    if conf.empty:
        return pd.DataFrame(columns=cols)
    if "id" in conf.columns:
        conf = conf.sort_values("id").groupby(["store_id", "sku_id", "alert_date"], as_index=False).tail(1)

    al = alerts.copy()
    al["store_id"] = al["store_id"].astype(str)
    al["sku_id"] = al["sku_id"].astype(str)
    al["date"] = pd.to_datetime(al["date"]).dt.normalize()
    if as_of is not None:
        al = al[al["date"] <= pd.Timestamp(as_of).normalize()]

    rows = []
    for r in conf.itertuples(index=False):
        start = pd.Timestamp(r.alert_date)
        end = start + pd.Timedelta(days=int(within_days))
        hit = al[
            (al["store_id"] == r.store_id) & (al["sku_id"] == r.sku_id)
            & (al["date"] > start) & (al["date"] <= end)
        ]
        if hit.empty:
            continue
        first = hit.sort_values("date").iloc[0]
        pname = first["product_name"] if "product_name" in hit.columns else getattr(r, "product_name", "")
        rows.append({
            "store_id": r.store_id,
            "sku_id": r.sku_id,
            "audit_alert_date": start.strftime("%Y-%m-%d"),
            "outcome": r.outcome,
            "recur_date": pd.Timestamp(first["date"]).strftime("%Y-%m-%d"),
            "days_after": int((pd.Timestamp(first["date"]) - start).days),
            "product_name": pname,
        })
    return pd.DataFrame(rows) if rows else pd.DataFrame(columns=cols)


def recurrence_set(
    audits: pd.DataFrame,
    alerts: pd.DataFrame,
    *,
    within_days: int = RECURRENCE_DAYS,
    as_of=None,
) -> set[tuple[str, str]]:
    """store_id, sku_id pairs that recurred after a confirmed phantom."""
    frame = find_recurrences(audits, alerts, within_days=within_days, as_of=as_of)
    if frame.empty:
        return set()
    return set(zip(frame["store_id"].astype(str), frame["sku_id"].astype(str)))


def enrich_audit_outcomes(
    audits: pd.DataFrame,
    post_metrics: pd.DataFrame,
    *,
    recurred_keys: set[tuple[str, str]] | None = None,
) -> pd.DataFrame:
    """Attach post-check metrics + labels to audit rows (keys: store_id, sku_id, alert_date)."""
    if audits is None or len(audits) == 0:
        return pd.DataFrame()
    out = audits.copy()
    out["store_id"] = out["store_id"].astype(str)
    out["sku_id"] = out["sku_id"].astype(str)
    out["alert_date"] = pd.to_datetime(out["alert_date"]).dt.strftime("%Y-%m-%d")
    recurred_keys = recurred_keys or set()

    if post_metrics is not None and len(post_metrics):
        m = post_metrics.copy()
        m["store_id"] = m["store_id"].astype(str)
        m["sku_id"] = m["sku_id"].astype(str)
        m["alert_date"] = pd.to_datetime(m["alert_date"]).dt.strftime("%Y-%m-%d")
        out = out.merge(m, on=["store_id", "sku_id", "alert_date"], how="left", suffixes=("", "_post"))
    else:
        for c in ("actual_units", "expected_units", "n_days", "n_observed", "n_missing", "on_hand_end"):
            if c not in out.columns:
                out[c] = np.nan

    labels = []
    for r in out.to_dict("records"):
        key = (str(r["store_id"]), str(r["sku_id"]))
        lab = label_post_check(
            actual_units=_f(r.get("actual_units"), 0.0),
            expected_units=_f(r.get("expected_units"), 0.0),
            n_days=int(_f(r.get("n_days"), 0) or 0),
            n_observed=int(_f(r.get("n_observed"), 0) or 0),
            n_missing=int(_f(r.get("n_missing"), 0) or 0),
            follow_up_needed=_truthy(r.get("follow_up_needed")),
            recurred=key in recurred_keys,
        )
        labels.append(lab)
    return pd.concat([out.reset_index(drop=True), pd.DataFrame(labels)], axis=1)


def summarize_post_check_signals(enriched: pd.DataFrame) -> dict[str, Any]:
    """Counts for Savings / Overview — labels only, no invented ₹."""
    empty = {
        "available": False,
        "n": 0,
        "by_label": {},
        "n_recovering": 0,
        "n_quiet": 0,
        "n_insufficient": 0,
        "n_recheck": 0,
        "note": (
            "Post-check sales signals use observed panel sales vs expected after the audit date. "
            "They are not recovered revenue and do not prove the inspection fixed the issue."
        ),
    }
    if enriched is None or len(enriched) == 0 or "label" not in enriched.columns:
        return empty
    vc = enriched["label"].value_counts().to_dict()
    return {
        "available": True,
        "n": int(len(enriched)),
        "by_label": vc,
        "n_recovering": int(vc.get(LABEL_RECOVERING, 0)),
        "n_quiet": int(vc.get(LABEL_QUIET, 0)),
        "n_insufficient": int(vc.get(LABEL_INSUFFICIENT, 0)),
        "n_recheck": int(vc.get(LABEL_RECHECK, 0)),
        "note": empty["note"],
    }
