"""Phase B — alert status & recent-check hygiene (ops display only).

Does not assign tickets, merge duplicates, or change ranking / submission.
Statuses are derived from the latest Physical Inspection audit for an alert key.
"""

from __future__ import annotations

from typing import Any

import pandas as pd

STATUS_TO_CHECK = "To check"
STATUS_INSPECTED = "Inspected"
STATUS_FOLLOW_UP = "Follow-up"
STATUS_CLOSED = "Closed"

STATUSES = (STATUS_TO_CHECK, STATUS_INSPECTED, STATUS_FOLLOW_UP, STATUS_CLOSED)

# Filters: "Inspected (any)" = Follow-up ∪ Closed ∪ Inspected
STATUS_FILTER_ANY_DONE = "Inspected (any done)"

COULD_NOT = "Could not inspect"
INCOMPLETE_ACTION = "Could not complete check"

# Soft duplicate window for "recently checked" chip (calendar days, inclusive of as-of).
RECENT_CHECK_DAYS = 7


def derive_alert_status(
    outcome: Any = None,
    follow_up_needed: Any = False,
    action_taken: Any = None,
) -> str:
    """Map latest audit fields → one of four statuses.

    Rules (mutually exclusive):
      - To check   — no audit, blank outcome, or «Could not inspect»
      - Follow-up  — real outcome and follow_up_needed
      - Inspected  — real outcome, no follow-up, but action missing / incomplete
      - Closed     — real outcome, no follow-up, action completed
    """
    if outcome is None or (isinstance(outcome, float) and pd.isna(outcome)):
        return STATUS_TO_CHECK
    text = str(outcome).strip()
    if not text or text == COULD_NOT:
        return STATUS_TO_CHECK

    flag = follow_up_needed
    if flag is None or (isinstance(flag, float) and pd.isna(flag)):
        flag = False
    if bool(int(flag)) if isinstance(flag, (int, float)) and not isinstance(flag, bool) else bool(flag):
        return STATUS_FOLLOW_UP

    act = (
        None
        if action_taken is None or (isinstance(action_taken, float) and pd.isna(action_taken))
        else str(action_taken).strip()
    )
    if not act or act == INCOMPLETE_ACTION:
        return STATUS_INSPECTED
    return STATUS_CLOSED


def _truthy_follow_up(v) -> bool:
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return False
    try:
        return bool(int(v))
    except (TypeError, ValueError):
        return bool(v)


def latest_audit_by_store_sku(audits: pd.DataFrame) -> pd.DataFrame:
    """One row per (store_id, sku_id) — latest by id (or created_at)."""
    if audits is None or len(audits) == 0:
        return pd.DataFrame(
            columns=[
                "store_id",
                "sku_id",
                "outcome",
                "follow_up_needed",
                "action_taken",
                "inspector",
                "alert_date",
                "created_at",
                "id",
            ]
        )
    a = audits.copy()
    a["store_id"] = a["store_id"].astype(str)
    a["sku_id"] = a["sku_id"].astype(str)
    if "id" in a.columns:
        a = a.sort_values("id")
    elif "created_at" in a.columns:
        a = a.sort_values("created_at")
    return a.groupby(["store_id", "sku_id"], as_index=False).tail(1)


def latest_audit_for_alert_date(audits: pd.DataFrame, alert_date) -> pd.DataFrame:
    """Latest audit per store×SKU restricted to one alert_date (Queue day)."""
    if audits is None or len(audits) == 0:
        return latest_audit_by_store_sku(audits)
    day = pd.Timestamp(alert_date).strftime("%Y-%m-%d")
    a = audits.copy()
    a["alert_date"] = a["alert_date"].astype(str).str[:10]
    return latest_audit_by_store_sku(a[a["alert_date"] == day])


def attach_queue_status(queue: pd.DataFrame, audits: pd.DataFrame, alert_date) -> pd.DataFrame:
    """Add status / inspector / audit fields for the Queue business date."""
    out = queue.copy()
    day_aud = latest_audit_for_alert_date(audits, alert_date)
    cols = [
        "store_id",
        "sku_id",
        "outcome",
        "follow_up_needed",
        "action_taken",
        "inspector",
        "alert_date",
        "created_at",
    ]
    have = [c for c in cols if c in day_aud.columns]
    if len(day_aud) and have:
        merge = day_aud[have].rename(
            columns={
                "outcome": "audit_outcome",
                "follow_up_needed": "audit_follow_up",
                "action_taken": "audit_action",
                "inspector": "done_by",
                "alert_date": "audit_alert_date",
                "created_at": "audit_created_at",
            }
        )
        out["store_id"] = out["store_id"].astype(str)
        out["sku_id"] = out["sku_id"].astype(str)
        out = out.merge(merge, on=["store_id", "sku_id"], how="left")
    else:
        out["audit_outcome"] = None
        out["audit_follow_up"] = False
        out["audit_action"] = None
        out["done_by"] = None
        out["audit_alert_date"] = None
        out["audit_created_at"] = None

    out["status"] = [
        derive_alert_status(r.audit_outcome, getattr(r, "audit_follow_up", False), getattr(r, "audit_action", None))
        for r in out.itertuples(index=False)
    ]
    return out


def status_matches_filter(status: str, selected: list[str] | tuple[str, ...] | None) -> bool:
    """True if row status passes the multiselect (empty selection = all)."""
    if not selected:
        return True
    if status in selected:
        return True
    if STATUS_FILTER_ANY_DONE in selected and status in (
        STATUS_INSPECTED,
        STATUS_FOLLOW_UP,
        STATUS_CLOSED,
    ):
        return True
    return False


def recent_check(
    audits: pd.DataFrame,
    store_id: str,
    sku_id: str,
    as_of,
    *,
    lookback_days: int = RECENT_CHECK_DAYS,
) -> dict | None:
    """Soft duplicate signal: prior usable inspection for same store×SKU in the lookback window.

    Uses alert_date when present, else created_at date. Excludes «Could not inspect».
    Returns None when nothing recent — never suppresses the alert.
    """
    if audits is None or len(audits) == 0:
        return None
    as_of_ts = pd.Timestamp(as_of).normalize()
    start = as_of_ts - pd.Timedelta(days=int(lookback_days))
    a = audits.copy()
    a["store_id"] = a["store_id"].astype(str)
    a["sku_id"] = a["sku_id"].astype(str)
    hit = a[(a["store_id"] == str(store_id)) & (a["sku_id"] == str(sku_id))]
    if hit.empty:
        return None

    def _row_day(row) -> pd.Timestamp | None:
        for col in ("alert_date", "created_at"):
            if col in row and pd.notna(row[col]):
                try:
                    return pd.Timestamp(str(row[col])[:10]).normalize()
                except Exception:
                    continue
        return None

    rows = []
    for _, row in hit.iterrows():
        outcome = row.get("outcome")
        if outcome is None or (isinstance(outcome, float) and pd.isna(outcome)) or str(outcome) == COULD_NOT:
            continue
        d = _row_day(row)
        # Strictly before as_of: today's own audit is shown via Status, not as "recent".
        if d is None or d < start or d >= as_of_ts:
            continue
        rows.append((d, row))
    if not rows:
        return None
    rows.sort(key=lambda x: (x[0], int(x[1]["id"]) if "id" in x[1] and pd.notna(x[1]["id"]) else 0))
    d, row = rows[-1]
    inspector = row.get("inspector")
    who = str(inspector).strip() if inspector is not None and str(inspector).strip() not in ("", "nan") else None
    return {
        "alert_date": d.strftime("%Y-%m-%d"),
        "outcome": str(row.get("outcome")),
        "action_taken": (str(row["action_taken"]) if pd.notna(row.get("action_taken")) else None),
        "done_by": who,
        "follow_up_needed": _truthy_follow_up(row.get("follow_up_needed")),
        "status": derive_alert_status(row.get("outcome"), row.get("follow_up_needed"), row.get("action_taken")),
        "lookback_days": int(lookback_days),
        "label": (
            f"Recently checked · {d.strftime('%d %b %Y')} · {row.get('outcome')}" + (f" · by {who}" if who else "")
        ),
    }


def recent_checks_for_frame(
    frame: pd.DataFrame,
    audits: pd.DataFrame,
    as_of,
    *,
    lookback_days: int = RECENT_CHECK_DAYS,
) -> pd.Series:
    """Per-row recent-check label (empty string if none)."""
    if frame is None or len(frame) == 0:
        return pd.Series(dtype=str)
    labels = []
    for r in frame.itertuples(index=False):
        info = recent_check(audits, r.store_id, r.sku_id, as_of, lookback_days=lookback_days)
        labels.append(info["label"] if info else "")
    return pd.Series(labels, index=frame.index, dtype=str)
