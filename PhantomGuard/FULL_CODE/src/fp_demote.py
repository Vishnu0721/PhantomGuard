"""Phase 1A — Soft demotion of the dominant ranks-9–20 FP pattern (ranking only).

Evidence (E0 FP file): tail FPs cluster on long zero-streaks with PEERS_SELLING +
STOCK_FROZEN; missed TPs often have *lower* hybrid risk. Soft multiply scores
before Top-K — never a hard ban, never touches labels or shipped models.

Disabled unless ranking.fp_demote.enabled is true.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import numpy as np
import pandas as pd

DEFAULTS: dict[str, Any] = {
    "enabled": False,
    # v1 peers+frozen@0.85 killed P@20 (0.414). Defaults = safer v2 narrow band.
    "min_peer_ratio_7": 0.85,
    "min_stock_unchanged_days": 10,
    "min_zero_streak": 10,
    "min_days_of_cover": 14,
    "velocity_bands": ["medium"],
    "score_mult": 0.90,
    "receipt_extra": {
        "enabled": True,
        "score_mult": 0.92,
    },
    "min_mult": 0.05,
}


def _cfg(block: Mapping[str, Any] | None) -> dict[str, Any]:
    out = {**DEFAULTS, **(block or {})}
    base_rx = dict(DEFAULTS["receipt_extra"])
    user_rx = (block or {}).get("receipt_extra") if isinstance((block or {}).get("receipt_extra"), dict) else {}
    out["receipt_extra"] = {**base_rx, **(user_rx or {})}
    return out


def fp_demote_multipliers(df: pd.DataFrame, fp_demote_cfg: Mapping[str, Any] | None) -> np.ndarray:
    """Per-row multiplier in (0, 1]; 1.0 = unchanged."""
    cfg = _cfg(fp_demote_cfg)
    n = len(df)
    mult = np.ones(n, dtype=float)
    if n == 0 or not cfg.get("enabled"):
        return mult

    peer = (
        pd.to_numeric(df["peer_ratio_7"], errors="coerce").to_numpy(dtype=float)
        if "peer_ratio_7" in df.columns
        else np.full(n, np.nan)
    )
    frozen = (
        pd.to_numeric(df["stock_unchanged_days"], errors="coerce").to_numpy(dtype=float)
        if "stock_unchanged_days" in df.columns
        else np.full(n, np.nan)
    )
    streak = (
        pd.to_numeric(df["zero_streak"], errors="coerce").to_numpy(dtype=float)
        if "zero_streak" in df.columns
        else np.full(n, np.nan)
    )
    cover = (
        pd.to_numeric(df["days_of_cover"], errors="coerce").to_numpy(dtype=float)
        if "days_of_cover" in df.columns
        else np.full(n, np.nan)
    )
    band = (
        df["velocity_band"].astype(str).to_numpy()
        if "velocity_band" in df.columns
        else np.array([""] * n, dtype=object)
    )

    min_peer = float(cfg.get("min_peer_ratio_7", 0.85))
    min_frozen = float(cfg.get("min_stock_unchanged_days", 10))
    min_streak = float(cfg.get("min_zero_streak", 10))
    min_cover = float(cfg.get("min_days_of_cover", 0))
    bands = set(cfg.get("velocity_bands") or [])
    demote = float(np.clip(float(cfg.get("score_mult", 0.90)), float(cfg.get("min_mult", 0.05)), 1.0))

    hit = (
        np.isfinite(peer)
        & (peer >= min_peer)
        & np.isfinite(frozen)
        & (frozen >= min_frozen)
        & np.isfinite(streak)
        & (streak >= min_streak)
    )
    if min_cover > 0:
        hit = hit & np.isfinite(cover) & (cover >= min_cover)
    if bands:
        hit = hit & np.isin(band, list(bands))
    mult = np.where(hit, mult * demote, mult)

    rx = cfg.get("receipt_extra") or {}
    if rx.get("enabled") and "receipt_before_streak" in df.columns:
        rec = df["receipt_before_streak"]
        if rec.dtype == bool:
            rec_ok = rec.to_numpy(dtype=bool)
        else:
            rec_ok = rec.fillna(False).astype(str).str.lower().isin(("true", "1", "yes")).to_numpy()
        extra = float(np.clip(float(rx.get("score_mult", 0.90)), float(cfg.get("min_mult", 0.05)), 1.0))
        mult = np.where(hit & rec_ok, mult * extra, mult)

    return np.clip(mult, float(cfg.get("min_mult", 0.05)), None)


def apply_fp_demote(
    df: pd.DataFrame,
    fp_demote_cfg: Mapping[str, Any] | None,
    *,
    score_col: str = "score",
    risk_col: str | None = "risk_score",
) -> pd.DataFrame:
    """Return a copy with score/risk multiplied. No-op when disabled or empty."""
    cfg = _cfg(fp_demote_cfg)
    if df is None or len(df) == 0 or not cfg.get("enabled"):
        return df
    out = df.copy()
    m = fp_demote_multipliers(out, cfg)
    if score_col in out.columns:
        s = pd.to_numeric(out[score_col], errors="coerce").to_numpy(dtype=float)
        out[score_col] = s * m
    if risk_col and risk_col in out.columns:
        r = pd.to_numeric(out[risk_col], errors="coerce").to_numpy(dtype=float)
        out[risk_col] = np.clip(r * m, 0.0, 100.0)
    out["fp_demote_mult"] = m
    return out
