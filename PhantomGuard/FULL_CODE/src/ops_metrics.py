"""Phase 4 — operational value metrics from Physical Inspection audits.

Confirmed / false alarms / latency / hint calibration. Never invents recovered ₹
or retrains models. Empty audits → available=False (honest empty state).
"""

from __future__ import annotations

from typing import Any

import pandas as pd

from .audit_service import CONFIRMED, NOT_PHANTOM

# Outcomes that mean a shelf visit finished with a clear finding (excludes could-not).
ACTIONABLE = (
    CONFIRMED
    | NOT_PHANTOM
    | {
        "Item in backroom / misplaced",
        "Product delisted / not ranged",
    }
)

# WP1.2 — below this sample size, rates are labelled insufficient (never auto-suppress alerts).
HINT_MIN_N = 20


def _as_day(s) -> pd.Series:
    return pd.to_datetime(s, errors="coerce").dt.normalize()


def summarize_ops_value(
    audits: pd.DataFrame,
    *,
    alerts: pd.DataFrame | None = None,
) -> dict[str, Any]:
    """Aggregate shelf-check outcomes for managers / judges."""
    if audits is None or len(audits) == 0:
        return {
            "available": False,
            "reason": "No Physical Inspection audits yet — record shelf checks to unlock ops KPIs.",
            "n_audits": 0,
        }

    df = audits.copy()
    # Latest per alert key when id present
    if "id" in df.columns:
        df = df.sort_values("id").groupby(["alert_date", "store_id", "sku_id"], as_index=False).tail(1)

    n = len(df)
    outcomes = df["outcome"].astype(str) if "outcome" in df.columns else pd.Series([""] * n)
    confirmed = int(outcomes.isin(CONFIRMED).sum())
    false_alarm = int(outcomes.isin(NOT_PHANTOM).sum())
    could_not = int((outcomes == "Could not inspect").sum())
    actionable = int(outcomes.isin(ACTIONABLE).sum())
    precision = (confirmed / actionable) if actionable else None

    # Time-to-check: alert_date → created_at (calendar days)
    latency = None
    if "alert_date" in df.columns and "created_at" in df.columns:
        start = _as_day(df["alert_date"])
        done = _as_day(df["created_at"])
        lag = (done - start).dt.days
        lag = lag[lag.notna() & (lag >= 0)]
        if len(lag):
            latency = {
                "n": int(len(lag)),
                "median_days": float(lag.median()),
                "mean_days": float(lag.mean()),
                "p90_days": float(lag.quantile(0.9)),
            }

    by_store = []
    if "store_id" in df.columns:
        for sid, g in df.groupby(df["store_id"].astype(str)):
            oc = g["outcome"].astype(str) if "outcome" in g.columns else pd.Series(dtype=str)
            act = int(oc.isin(ACTIONABLE).sum())
            conf = int(oc.isin(CONFIRMED).sum())
            by_store.append(
                {
                    "store_id": sid,
                    "audits": int(len(g)),
                    "confirmed": conf,
                    "false_alarm": int(oc.isin(NOT_PHANTOM).sum()),
                    "audit_precision": (conf / act) if act else None,
                }
            )
        by_store = sorted(by_store, key=lambda r: (-r["audits"], r["store_id"]))

    # Hint calibration: join latest alerts cause hint when available
    hint = {"available": False, "reason": "need alerts with possible_cause_code"}
    if alerts is not None and len(alerts) and "possible_cause_code" in alerts.columns:
        a = alerts.copy()
        a["store_id"] = a["store_id"].astype(str)
        a["sku_id"] = a["sku_id"].astype(str)
        if "date" in a.columns:
            a["alert_date"] = pd.to_datetime(a["date"]).dt.strftime("%Y-%m-%d")
        if all(c in df.columns for c in ("alert_date", "store_id", "sku_id")):
            left = df.copy()
            left["alert_date"] = left["alert_date"].astype(str).str[:10]
            left["store_id"] = left["store_id"].astype(str)
            left["sku_id"] = left["sku_id"].astype(str)
            # one cause per store×sku from any overlapping alert row
            cause = a.groupby(["store_id", "sku_id"], as_index=False)["possible_cause_code"].agg(
                lambda s: s.dropna().astype(str).iloc[-1] if len(s.dropna()) else ""
            )
            m = left.merge(cause, on=["store_id", "sku_id"], how="left")
            m = m[m["possible_cause_code"].astype(str).str.len() > 0]
            if len(m):
                rows = []
                for code, g in m.groupby(m["possible_cause_code"].astype(str)):
                    oc = g["outcome"].astype(str)
                    act = int(oc.isin(ACTIONABLE).sum())
                    n = int(len(g))
                    status = "ok" if n >= HINT_MIN_N else "insufficient"
                    rows.append(
                        {
                            "cause_hint": code,
                            "n": n,
                            "status": status,
                            "confirmed_rate": (int(oc.isin(CONFIRMED).sum()) / act) if act and status == "ok" else None,
                            "false_alarm_rate": (int(oc.isin(NOT_PHANTOM).sum()) / act)
                            if act and status == "ok"
                            else None,
                            "evidence_label": (
                                f"{n} checks"
                                if status == "ok"
                                else f"insufficient evidence (n={n}, need ≥{HINT_MIN_N})"
                            ),
                        }
                    )
                hint = {
                    "available": True,
                    "min_n": HINT_MIN_N,
                    "by_cause": sorted(rows, key=lambda r: -r["n"]),
                    "note": (
                        "Soft calibration only — hints stay unconfirmed. "
                        f"Rates hide until n≥{HINT_MIN_N}; never auto-suppresses alerts."
                    ),
                }
            else:
                hint = {"available": False, "reason": "no overlapping alert×audit cause hints"}

    return {
        "available": True,
        "n_audits": n,
        "confirmed": confirmed,
        "false_alarm": false_alarm,
        "could_not_inspect": could_not,
        "actionable": actionable,
        "audit_precision": precision,
        "by_outcome": outcomes.value_counts().to_dict(),
        "time_to_check": latency,
        "by_store": by_store[:25],
        "hint_calibration": hint,
        "note": (
            "Ops KPIs use saved Physical Inspection rows only. They do not change ranking, submission, or models."
        ),
    }
