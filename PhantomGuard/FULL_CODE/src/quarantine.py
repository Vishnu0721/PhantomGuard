"""WP1.1 — Data-quality quarantine lane (display / cases).

Tags alerts `lane=actionable|quarantine` from caveats and data-validity signals
**after** scoring. Does not rewrite risk scores. Submission export is unchanged
unless `ranking.quarantine_affects_submission` is explicitly true.

Tagging is vectorized — row-wise Python loops over ~250k alert rows made every
Streamlit navigation take ~10s.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

LANE_ACTIONABLE = "actionable"
LANE_QUARANTINE = "quarantine"

# Caveat / reason tokens that burn floor labor if treated as shelf phantoms.
_DEFAULT_QUARANTINE_TOKENS = (
    "PEERS_ALSO_LOW",
    "STORE_WIDE_ZEROS",
    "NOT_A_LOCAL_SHELF_SIGNAL",
    "STORE_CLOSED_PAD",
)

# Phase 1B — display-only: long frozen silence while peers still sell (common E0 FP pattern).
# Does NOT change submission unless ranking.quarantine_affects_submission is true.
_DEFAULT_FROZEN_PEERS = {
    "enabled": True,
    "min_peer_ratio_7": 0.70,
    "min_stock_unchanged_days": 7,
    "min_zero_streak": 7,
    "require_reason_codes": True,  # need PEERS_SELLING + STOCK_FROZEN when codes present
}

_BLOB_COLS = (
    "caveats",
    "reasons",
    "reason_codes",
    "possible_cause_code",
    "possible_cause_label",
)


def _text_blob(row: pd.Series) -> str:
    parts = []
    for col in _BLOB_COLS:
        if col in row.index and pd.notna(row[col]):
            parts.append(str(row[col]))
    return " | ".join(parts).upper()


def quarantine_reason(row: pd.Series, *, tokens: tuple[str, ...] = _DEFAULT_QUARANTINE_TOKENS) -> str | None:
    """Return a short quarantine reason, or None if actionable (single-row helper)."""
    blob = _text_blob(row)
    hit = [t for t in tokens if t in blob]
    if "sales_observed" in row.index and row["sales_observed"] is False:
        hit.append("SALES_NOT_OBSERVED")
    if "inventory_valid" in row.index and row["inventory_valid"] is False:
        hit.append("INVENTORY_INVALID")
    if str(row.get("list_tier", "")).lower() == "closure_pad":
        hit.append("CLOSURE_PAD")
    if not hit:
        return None
    seen: list[str] = []
    for t in hit:
        if t not in seen:
            seen.append(t)
    return ", ".join(seen)


def _explicit_false_mask(series: pd.Series) -> np.ndarray:
    """True only where the value is explicitly False (not NA / empty)."""
    vals = series.to_numpy(dtype=object, copy=False)
    return np.fromiter((v is False for v in vals), dtype=bool, count=len(vals))


def _build_reasons_vectorized(
    frame: pd.DataFrame,
    *,
    tokens: tuple[str, ...],
) -> list[str | None]:
    n = len(frame)
    parts: list[pd.Series] = []
    for col in _BLOB_COLS:
        if col in frame.columns:
            parts.append(frame[col].fillna("").astype(str))
    if parts:
        blob = parts[0]
        for p in parts[1:]:
            blob = blob + " | " + p
        blob_vals = blob.str.upper().to_numpy()
    else:
        blob_vals = np.array([""] * n, dtype=object)

    # Masks per token (vectorized contains), then assemble reason strings once.
    token_masks = [pd.Series(blob_vals).str.contains(tok, regex=False, na=False).to_numpy() for tok in tokens]
    so_mask = (
        _explicit_false_mask(frame["sales_observed"]) if "sales_observed" in frame.columns else np.zeros(n, dtype=bool)
    )
    iv_mask = (
        _explicit_false_mask(frame["inventory_valid"])
        if "inventory_valid" in frame.columns
        else np.zeros(n, dtype=bool)
    )
    closure_mask = (
        frame["list_tier"].fillna("").astype(str).str.lower().eq("closure_pad").to_numpy()
        if "list_tier" in frame.columns
        else np.zeros(n, dtype=bool)
    )

    any_hit = so_mask | iv_mask | closure_mask
    for m in token_masks:
        any_hit = any_hit | m
    reasons: list[str | None] = [None] * n
    for i in np.flatnonzero(any_hit):
        hits: list[str] = [tok for tok, m in zip(tokens, token_masks, strict=False) if m[i]]
        if so_mask[i]:
            hits.append("SALES_NOT_OBSERVED")
        if iv_mask[i]:
            hits.append("INVENTORY_INVALID")
        if closure_mask[i]:
            hits.append("CLOSURE_PAD")
        reasons[int(i)] = ", ".join(hits)
    return reasons


def _frozen_peers_mask(
    frame: pd.DataFrame,
    rule: dict[str, Any] | None = None,
) -> np.ndarray:
    """True where PEERS_SELLING + STOCK_FROZEN long-streak pattern should be display-quarantined."""
    cfg = {**_DEFAULT_FROZEN_PEERS, **(rule or {})}
    n = len(frame)
    if n == 0 or not cfg.get("enabled"):
        return np.zeros(n, dtype=bool)
    peer = (
        pd.to_numeric(frame["peer_ratio_7"], errors="coerce").to_numpy(dtype=float)
        if "peer_ratio_7" in frame.columns
        else np.full(n, np.nan)
    )
    frozen = (
        pd.to_numeric(frame["stock_unchanged_days"], errors="coerce").to_numpy(dtype=float)
        if "stock_unchanged_days" in frame.columns
        else np.full(n, np.nan)
    )
    streak = (
        pd.to_numeric(frame["zero_streak"], errors="coerce").to_numpy(dtype=float)
        if "zero_streak" in frame.columns
        else np.full(n, np.nan)
    )
    hit = (
        np.isfinite(peer)
        & (peer >= float(cfg.get("min_peer_ratio_7", 0.70)))
        & np.isfinite(frozen)
        & (frozen >= float(cfg.get("min_stock_unchanged_days", 7)))
        & np.isfinite(streak)
        & (streak >= float(cfg.get("min_zero_streak", 7)))
    )
    if cfg.get("require_reason_codes") and "reason_codes" in frame.columns:
        codes = frame["reason_codes"].fillna("").astype(str).str.upper()
        hit = hit & codes.str.contains("PEERS_SELLING", regex=False) & codes.str.contains("STOCK_FROZEN", regex=False)
    return hit.to_numpy() if hasattr(hit, "to_numpy") else np.asarray(hit, dtype=bool)


def tag_alert_lanes(
    alerts: pd.DataFrame,
    *,
    tokens: tuple[str, ...] | None = None,
    frozen_peers_cfg: dict[str, Any] | None = None,
) -> pd.DataFrame:
    """Add `lane` and `quarantine_reason` columns. Idempotent."""
    if alerts is None or alerts.empty:
        out = alerts.copy() if alerts is not None else pd.DataFrame()
        if "lane" not in out.columns:
            out["lane"] = []
        if "quarantine_reason" not in out.columns:
            out["quarantine_reason"] = []
        return out
    out = alerts.copy()
    if "lane" in out.columns and "quarantine_reason" in out.columns:
        return out
    tok = tokens or _DEFAULT_QUARANTINE_TOKENS
    reasons = _build_reasons_vectorized(out, tokens=tok)
    fp_mask = _frozen_peers_mask(out, frozen_peers_cfg)
    for i in np.flatnonzero(fp_mask):
        extra = "FROZEN_PEERS_LONG_STREAK"
        if reasons[int(i)]:
            if extra not in reasons[int(i)]:
                reasons[int(i)] = f"{reasons[int(i)]}, {extra}"
        else:
            reasons[int(i)] = extra
    out["quarantine_reason"] = reasons
    out["lane"] = np.where(
        pd.Series(reasons, index=out.index).notna(),
        LANE_QUARANTINE,
        LANE_ACTIONABLE,
    )
    return out


def actionable_alerts(alerts: pd.DataFrame) -> pd.DataFrame:
    if alerts is None or alerts.empty:
        return alerts
    if "lane" not in alerts.columns:
        alerts = tag_alert_lanes(alerts)
    return alerts[alerts["lane"] == LANE_ACTIONABLE].copy()


def quarantine_alerts(alerts: pd.DataFrame) -> pd.DataFrame:
    if alerts is None or alerts.empty:
        return alerts
    if "lane" not in alerts.columns:
        alerts = tag_alert_lanes(alerts)
    return alerts[alerts["lane"] == LANE_QUARANTINE].copy()


def quarantine_summary(alerts: pd.DataFrame) -> dict[str, Any]:
    if alerts is None or len(alerts) == 0:
        return {"available": False, "n_total": 0, "n_actionable": 0, "n_quarantine": 0}
    tagged = tag_alert_lanes(alerts) if "lane" not in alerts.columns else alerts
    n_q = int((tagged["lane"] == LANE_QUARANTINE).sum())
    n_a = int((tagged["lane"] == LANE_ACTIONABLE).sum())
    return {
        "available": True,
        "n_total": int(len(tagged)),
        "n_actionable": n_a,
        "n_quarantine": n_q,
        "quarantine_share": (n_q / len(tagged)) if len(tagged) else 0.0,
    }
