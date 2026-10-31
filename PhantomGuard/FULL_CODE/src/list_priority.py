"""Phase 1–2 list-priority adjustments (ranking only).

Soft multipliers on detector scores before Top-K selection:
  Phase 1 — early urgency for fast/medium movers on short zero runs; promo soft boost
  Phase 2 — demote slow movers with weak surprise (not a hard ban)

Does not train models, invent labels, or treat missing sales as zero.
Disabled unless ranking.list_priority.enabled is true.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import numpy as np
import pandas as pd

DEFAULTS: dict[str, Any] = {
    "enabled": False,
    "early_urgency": {
        "enabled": True,
        "max_streak_days": 2,
        "min_base_rate": 1.0,
        "min_surprise": 2.0,
        "velocity_bands": ["fast"],
        "score_mult": 1.15,
    },
    "promo_boost": {
        "enabled": True,
        "min_promo_days_in_streak": 2,
        "score_mult": 1.15,
    },
    "slow_demote": {
        "enabled": True,
        "velocity_band": "slow",
        "max_surprise": 1.5,
        "max_streak_days": 10,
        "score_mult": 0.70,
    },
}


def _cfg(block: Mapping[str, Any] | None) -> dict[str, Any]:
    """Merge user block onto defaults (one level deep for known sub-keys)."""
    out = {**DEFAULTS, **(block or {})}
    for key in ("early_urgency", "promo_boost", "slow_demote"):
        base = dict(DEFAULTS[key])
        user = (block or {}).get(key) if isinstance((block or {}).get(key), dict) else {}
        out[key] = {**base, **(user or {})}
    return out


def priority_multipliers(df: pd.DataFrame, list_priority_cfg: Mapping[str, Any] | None) -> np.ndarray:
    """Per-row multiplier (≥0). 1.0 = unchanged. Safe when columns are missing."""
    cfg = _cfg(list_priority_cfg)
    n = len(df)
    mult = np.ones(n, dtype=float)
    if n == 0 or not cfg.get("enabled"):
        return mult

    streak = (
        pd.to_numeric(df["zero_streak"], errors="coerce").to_numpy(dtype=float)
        if "zero_streak" in df.columns
        else np.full(n, np.nan)
    )
    surprise = (
        pd.to_numeric(df["surprise"], errors="coerce").to_numpy(dtype=float)
        if "surprise" in df.columns
        else np.full(n, np.nan)
    )
    base = (
        pd.to_numeric(df["base_rate"], errors="coerce").to_numpy(dtype=float)
        if "base_rate" in df.columns
        else np.full(n, np.nan)
    )
    band = (
        df["velocity_band"].astype(str).to_numpy()
        if "velocity_band" in df.columns
        else np.array([""] * n, dtype=object)
    )
    promo = (
        pd.to_numeric(df["promo_days_in_streak"], errors="coerce").to_numpy(dtype=float)
        if "promo_days_in_streak" in df.columns
        else np.zeros(n, dtype=float)
    )

    # --- Phase 1a: early urgency (short silence + meaningful demand) ---
    eu = cfg["early_urgency"]
    if eu.get("enabled"):
        bands = set(eu.get("velocity_bands") or ["fast", "medium"])
        max_s = float(eu.get("max_streak_days", 3))
        min_br = float(eu.get("min_base_rate", 0.8))
        min_sur = float(eu.get("min_surprise", 1.5))
        boost = float(eu.get("score_mult", 1.25))
        ok_band = np.isin(band, list(bands))
        ok_streak = np.isfinite(streak) & (streak >= 1) & (streak <= max_s)
        ok_demand = (np.isfinite(base) & (base >= min_br)) | (np.isfinite(surprise) & (surprise >= min_sur))
        hit = ok_band & ok_streak & ok_demand
        mult = np.where(hit, mult * boost, mult)

    # --- Phase 1b: promo soft boost (never hard force-to-top) ---
    pb = cfg["promo_boost"]
    if pb.get("enabled"):
        need = float(pb.get("min_promo_days_in_streak", 1))
        boost = float(pb.get("score_mult", 1.30))
        hit = np.isfinite(promo) & (promo >= need) & np.isfinite(streak) & (streak >= 1)
        mult = np.where(hit, mult * boost, mult)

    # --- Phase 2: slow-mover demotion (weak surprise, not endless silence) ---
    sd = cfg["slow_demote"]
    if sd.get("enabled"):
        vb = str(sd.get("velocity_band", "slow"))
        max_sur = float(sd.get("max_surprise", 2.0))
        max_st = float(sd.get("max_streak_days", 14))
        demote = float(sd.get("score_mult", 0.55))
        # Keep demote in (0, 1]; never zero out (hard ban forbidden).
        demote = float(np.clip(demote, 0.05, 1.0))
        weak = (~np.isfinite(surprise)) | (surprise < max_sur)
        shortish = np.isfinite(streak) & (streak < max_st)
        hit = (band == vb) & weak & shortish
        mult = np.where(hit, mult * demote, mult)

    return np.clip(mult, 0.0, None)


def apply_list_priority(
    df: pd.DataFrame,
    list_priority_cfg: Mapping[str, Any] | None,
    *,
    score_col: str = "score",
    risk_col: str | None = "risk_score",
) -> pd.DataFrame:
    """Return a copy with score/risk multiplied. No-op when disabled or empty."""
    cfg = _cfg(list_priority_cfg)
    if df is None or len(df) == 0 or not cfg.get("enabled"):
        return df
    out = df.copy()
    m = priority_multipliers(out, cfg)
    if score_col in out.columns:
        s = pd.to_numeric(out[score_col], errors="coerce").to_numpy(dtype=float)
        out[score_col] = s * m
    if risk_col and risk_col in out.columns:
        r = pd.to_numeric(out[risk_col], errors="coerce").to_numpy(dtype=float)
        # Keep risk on a 0–100-ish scale for UI; clip after boost.
        out[risk_col] = np.clip(r * m, 0.0, 100.0)
    return out
