"""Relative / peer-normalized features for fill ranking and leakage-safe retrain packs.

All features are past/same-day observables already on the panel — never labels.
Store-day relatives use only that store-day's candidate pool (no future days).

Default: off for shipped ranking. Use from surgery / experiment scripts.
Adding these to MODEL_FEATURES requires a gated retrain (injection selection only).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import numpy as np
import pandas as pd

# Candidate names for a future leakage-safe retrain (not wired into MODEL_FEATURES yet).
RELATIVE_FEATURE_NAMES = [
    "streak_vs_expected_gap",
    "surprise_vs_store_day_median",
    "surprise_vs_store_day_p75",
    "risk_vs_store_day_median",
    "peer_ratio_vs_1",
    "expected_units_in_streak_rel",
]

DEFAULTS: dict[str, Any] = {
    "enabled": False,
    # Mild fill ranking: blend risk with relative surprise/streak (not a hard global mult).
    "fill_blend": {
        "enabled": True,
        "risk_weight": 1.0,
        "surprise_z_weight": 0.15,
        "streak_gap_weight": 0.10,
        "peer_gap_weight": 0.05,
    },
}


def _num(df: pd.DataFrame, col: str) -> np.ndarray:
    n = len(df)
    if col not in df.columns:
        return np.full(n, np.nan)
    return pd.to_numeric(df[col], errors="coerce").to_numpy(dtype=float)


def add_relative_features(df: pd.DataFrame) -> pd.DataFrame:
    """Add relative features in-place copy; requires date/store_id grouping."""
    out = df.copy()
    n = len(out)
    if n == 0:
        for c in RELATIVE_FEATURE_NAMES:
            out[c] = np.nan
        return out

    out["date"] = pd.to_datetime(out["date"])
    out["store_id"] = out["store_id"].astype(str)

    streak = _num(out, "zero_streak")
    base = _num(out, "base_rate")
    with np.errstate(divide="ignore", invalid="ignore"):
        expected_gap = np.where(np.isfinite(base) & (base > 1e-6), 1.0 / base, np.nan)
        out["streak_vs_expected_gap"] = np.where(
            np.isfinite(expected_gap) & (expected_gap > 0),
            streak / expected_gap,
            np.nan,
        )

    exp_streak = _num(out, "expected_units_in_streak")
    # Normalize by a mild floor so zeros don't explode
    out["expected_units_in_streak_rel"] = np.where(
        np.isfinite(exp_streak),
        exp_streak / (1.0 + np.clip(streak, 0, 30)),
        np.nan,
    )

    peer = _num(out, "peer_ratio_7")
    out["peer_ratio_vs_1"] = np.where(np.isfinite(peer), peer - 1.0, np.nan)

    surprise = _num(out, "surprise")
    risk = _num(out, "risk_score")
    if "risk_score" not in out.columns and "score" in out.columns:
        risk = _num(out, "score")

    # Store-day medians / p75 for surprise and risk
    g = out.groupby(["date", "store_id"], sort=False)
    med_s = g["surprise"].transform(lambda s: pd.to_numeric(s, errors="coerce").median()) if "surprise" in out.columns else pd.Series(np.nan, index=out.index)
    p75_s = g["surprise"].transform(lambda s: pd.to_numeric(s, errors="coerce").quantile(0.75)) if "surprise" in out.columns else pd.Series(np.nan, index=out.index)
    med_r_src = "risk_score" if "risk_score" in out.columns else ("score" if "score" in out.columns else None)
    med_r = (
        g[med_r_src].transform(lambda s: pd.to_numeric(s, errors="coerce").median())
        if med_r_src
        else pd.Series(np.nan, index=out.index)
    )

    med_s_a = pd.to_numeric(med_s, errors="coerce").to_numpy(dtype=float)
    p75_s_a = pd.to_numeric(p75_s, errors="coerce").to_numpy(dtype=float)
    med_r_a = pd.to_numeric(med_r, errors="coerce").to_numpy(dtype=float)

    out["surprise_vs_store_day_median"] = np.where(
        np.isfinite(surprise) & np.isfinite(med_s_a), surprise - med_s_a, np.nan
    )
    out["surprise_vs_store_day_p75"] = np.where(
        np.isfinite(surprise) & np.isfinite(p75_s_a), surprise - p75_s_a, np.nan
    )
    out["risk_vs_store_day_median"] = np.where(
        np.isfinite(risk) & np.isfinite(med_r_a), risk - med_r_a, np.nan
    )
    return out


def apply_relative_fill_scores(
    df: pd.DataFrame,
    relative_cfg: Mapping[str, Any] | None = None,
) -> pd.DataFrame:
    """Blend risk_score with relative cues for fill ranking (score-only)."""
    blend = {**(DEFAULTS.get("fill_blend") or {}), **((relative_cfg or {}).get("fill_blend") or {})}
    out = add_relative_features(df)
    if not blend.get("enabled", True):
        return out
    if "risk_score" not in out.columns:
        if "score" in out.columns:
            out["risk_score"] = pd.to_numeric(out["score"], errors="coerce")
        else:
            return out

    risk = pd.to_numeric(out["risk_score"], errors="coerce").to_numpy(dtype=float)
    # z-ish: surprise vs median, clipped
    s_delta = pd.to_numeric(out["surprise_vs_store_day_median"], errors="coerce").to_numpy(dtype=float)
    streak_gap = pd.to_numeric(out["streak_vs_expected_gap"], errors="coerce").to_numpy(dtype=float)
    peer_gap = pd.to_numeric(out["peer_ratio_vs_1"], errors="coerce").to_numpy(dtype=float)

    s_term = np.where(np.isfinite(s_delta), np.clip(s_delta, -2.0, 3.0), 0.0)
    st_term = np.where(np.isfinite(streak_gap), np.clip(streak_gap - 1.0, -2.0, 4.0), 0.0)
    p_term = np.where(np.isfinite(peer_gap), np.clip(peer_gap, -1.0, 2.0), 0.0)

    # Scale additive terms relative to typical risk (~50–90) so weights stay mild
    scale = np.where(np.isfinite(risk) & (risk > 1), risk, 50.0)
    adj = (
        float(blend.get("risk_weight", 1.0)) * risk
        + float(blend.get("surprise_z_weight", 0.15)) * scale * s_term
        + float(blend.get("streak_gap_weight", 0.10)) * scale * st_term
        + float(blend.get("peer_gap_weight", 0.05)) * scale * p_term
    )
    out["risk_score"] = adj
    out["score"] = adj
    out["relative_fill_adj"] = adj
    return out
