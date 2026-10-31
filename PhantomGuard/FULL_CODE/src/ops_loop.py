"""Phase A — close-the-loop visibility helpers (display only).

No ranking, training, or submission side effects. Alert keys are stable strings for
operators; they are not a ticketing system.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from pathlib import Path

import pandas as pd

# Industry close-the-loop steps (order fixed).
LOOP_STEPS: tuple[tuple[str, str, str], ...] = (
    ("detect", "1. Detect", "Rank suspicious products"),
    ("investigate", "2. Investigate", "Shelf, backroom, records, data quality"),
    ("record", "3. Record finding", "Misplaced, theft, damage, data error, empty, or clear"),
    ("action", "4. Take action", "Replenish, loss review, correct record, or demand review"),
    ("verify", "5. Verify outcome", "Did availability / sales improve? Did it recur?"),
)

# Pages → which loop step(s) are "you are here" (Verify stays upcoming until Phase C).
PAGE_LOOP_STEP: dict[str, tuple[str, ...]] = {
    "executive_overview": ("detect",),
    "priority_queue": ("detect",),
    "sku_investigation": ("investigate",),
    "physical_inspection": ("record", "action", "verify"),
    "sales_opportunities": ("action",),
    "model_evaluation": ("detect",),
    "savings_calculator": ("verify",),  # verified ₹ only — not full outcome verify yet
}


def alert_key(date, store_id, sku_id) -> str:
    """Stable display id: YYYY-MM-DD|store_id|sku_id (no DB identity required)."""
    day = pd.Timestamp(date).strftime("%Y-%m-%d")
    return f"{day}|{store_id}|{sku_id}"


def alert_keys_frame(
    frame: pd.DataFrame, *, date_col: str = "date", store_col: str = "store_id", sku_col: str = "sku_id"
) -> pd.Series:
    """Vectorised alert_key for a frame (empty-safe)."""
    if frame is None or len(frame) == 0:
        return pd.Series(dtype=str)
    d = pd.to_datetime(frame[date_col]).dt.strftime("%Y-%m-%d")
    return d + "|" + frame[store_col].astype(str) + "|" + frame[sku_col].astype(str)


def normalize_current(current: str | Sequence[str] | None) -> set[str]:
    if current is None:
        return set()
    if isinstance(current, str):
        return {current}
    return {str(c) for c in current}


def loop_step_states(current: str | Sequence[str] | None) -> list[dict[str, str | bool]]:
    """Return step dicts with active / upcoming flags for rendering."""
    cur = normalize_current(current)
    known = {code for code, _, _ in LOOP_STEPS}
    bad = cur - known
    if bad:
        raise ValueError(f"Unknown loop step(s): {sorted(bad)}")
    out = []
    for code, title, blurb in LOOP_STEPS:
        out.append(
            {
                "code": code,
                "title": title,
                "blurb": blurb,
                "active": code in cur,
                # Verify stays quieter on pages that are not yet on that step.
                "upcoming": code == "verify" and code not in cur,
            }
        )
    return out


def data_freshness(
    *,
    business_date,
    panel_path: str | Path | None,
    alerts_path: str | Path | None = None,
    now: datetime | None = None,
) -> dict:
    """Human-readable freshness from file mtimes + selected business date (no invention)."""
    now = now or datetime.now()
    biz = pd.Timestamp(business_date).strftime("%Y-%m-%d") if business_date is not None else "—"
    panel_mtime = None
    alerts_mtime = None
    if panel_path and Path(panel_path).exists():
        panel_mtime = datetime.fromtimestamp(Path(panel_path).stat().st_mtime)
    if alerts_path and Path(alerts_path).exists():
        alerts_mtime = datetime.fromtimestamp(Path(alerts_path).stat().st_mtime)

    def _fmt(ts: datetime | None) -> str:
        if ts is None:
            return "missing"
        return ts.strftime("%d %b %Y %H:%M")

    age_hours = None
    ref = panel_mtime or alerts_mtime
    if ref is not None:
        age_hours = max((now - ref).total_seconds() / 3600.0, 0.0)

    return {
        "business_date": biz,
        "panel_mtime": panel_mtime,
        "alerts_mtime": alerts_mtime,
        "panel_mtime_label": _fmt(panel_mtime),
        "alerts_mtime_label": _fmt(alerts_mtime),
        "age_hours": age_hours,
        "chip_business": f"Business date {pd.Timestamp(biz):%d %b %Y}" if biz != "—" else "Business date —",
        "chip_panel": f"Panel file {_fmt(panel_mtime)}",
        "summary": (
            f"Business {biz} · scored panel {_fmt(panel_mtime)}"
            + (f" · alerts {_fmt(alerts_mtime)}" if alerts_mtime else "")
        ),
    }


def eval_freshness(
    *,
    panel_path: str | Path | None,
    score_path: str | Path | None,
    score_source: str | None = None,
    now: datetime | None = None,
) -> dict:
    """File ages for Model Evaluation — freshness only, not performance drift monitoring."""
    now = now or datetime.now()

    def _mtime(path: str | Path | None) -> datetime | None:
        if path and Path(path).exists():
            return datetime.fromtimestamp(Path(path).stat().st_mtime)
        return None

    def _fmt(ts: datetime | None) -> str:
        return "missing" if ts is None else ts.strftime("%d %b %Y %H:%M")

    def _age_h(ts: datetime | None) -> float | None:
        if ts is None:
            return None
        return max((now - ts).total_seconds() / 3600.0, 0.0)

    panel_mtime = _mtime(panel_path)
    score_mtime = _mtime(score_path)
    src = (score_source or "unknown").strip().lower()
    src_label = {
        "live": "live score_dev_window report",
        "snapshot": "committed docs snapshot",
    }.get(src, src or "unknown")

    return {
        "panel_mtime": panel_mtime,
        "score_mtime": score_mtime,
        "panel_mtime_label": _fmt(panel_mtime),
        "score_mtime_label": _fmt(score_mtime),
        "panel_age_hours": _age_h(panel_mtime),
        "score_age_hours": _age_h(score_mtime),
        "score_source": src,
        "score_source_label": src_label,
        "chip_panel": f"Scored panel {_fmt(panel_mtime)}",
        "chip_score": f"Public-dev file {_fmt(score_mtime)} ({src_label})",
        "note": (
            "These timestamps are file ages on disk. They are not a live drift monitor "
            "and do not replace re-running score_dev_window.py after a new pipeline run."
        ),
        "summary": f"Panel {_fmt(panel_mtime)} · public-dev {_fmt(score_mtime)} ({src_label})",
    }
