"""Phase A — stratified Top-K under a fixed budget (default K=20).

Idea: pure score-sort fills the list with late/high-confidence "safe" hits and starves
early-stage phantom runs. Stratification reserves a minority of slots for gated early
candidates so episode coverage can rise without dumping unfiltered day-1 zeros into the list.

Precision protection (non-negotiable for this module):
  * Early pool is gated (min surprise, min base_rate, short streak, velocity, shelf-preferred).
  * Safe pool still takes the majority of slots.
  * Disabled unless ranking.list_strata.enabled is true.

Does not use labels. Missing sales are never treated as zero here.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import numpy as np
import pandas as pd

DEFAULTS: dict[str, Any] = {
    "enabled": False,
    # Majority safe slots protect Precision@K; minority early slots target episode recall.
    "safe_slots": 17,
    "early_slots": 3,
    "early": {
        "min_streak": 1,
        "max_streak": 2,
        "min_surprise": 2.5,
        "min_base_rate": 1.2,
        "velocity_bands": ["fast"],
        # Require peers not failing too (local shelf signal) — uses shelf_mask upstream.
        "require_preferred_shelf": True,
        # Optional promo soft prefer inside early pool (sort key only; not a hard filter).
        "prefer_promo": True,
        # Precision floor: early row must score ≥ ratio × weakest safe pick on that store-day.
        # Stops weak day-1 guesses from displacing strong late hits (public-dev 14/6 taught this).
        "min_score_ratio_vs_safe_tail": 0.90,
    },
}


def _cfg(block: Mapping[str, Any] | None) -> dict[str, Any]:
    out = {**DEFAULTS, **(block or {})}
    early = dict(DEFAULTS["early"])
    user = (block or {}).get("early") if isinstance((block or {}).get("early"), dict) else {}
    out["early"] = {**early, **(user or {})}
    # Keep quotas sane relative to each other; caller still clips to k.
    out["safe_slots"] = int(max(1, out.get("safe_slots", 14)))
    out["early_slots"] = int(max(0, out.get("early_slots", 6)))
    return out


def early_candidate_mask(df: pd.DataFrame, strata_cfg: Mapping[str, Any] | None) -> np.ndarray:
    """Boolean mask for gated early-pool rows (label-free)."""
    cfg = _cfg(strata_cfg)
    n = len(df)
    if n == 0 or not cfg.get("enabled"):
        return np.zeros(n, dtype=bool)
    e = cfg["early"]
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

    ok_streak = (
        np.isfinite(streak) & (streak >= float(e.get("min_streak", 1))) & (streak <= float(e.get("max_streak", 3)))
    )
    ok_sur = np.isfinite(surprise) & (surprise >= float(e.get("min_surprise", 1.8)))
    ok_base = np.isfinite(base) & (base >= float(e.get("min_base_rate", 0.8)))
    bands = set(e.get("velocity_bands") or ["fast", "medium"])
    ok_band = np.isin(band, list(bands))
    # Demand gate: need either meaningful surprise OR solid base rate (not both mandatory
    # when one is strong) — keeps precision from "any short zero".
    ok_demand = ok_sur | (ok_base & (surprise >= float(e.get("min_surprise", 1.8)) * 0.75))
    return ok_streak & ok_band & ok_demand


def _early_sort_key(df: pd.DataFrame, prefer_promo: bool) -> pd.DataFrame:
    out = df.copy()
    if prefer_promo and "promo_days_in_streak" in out.columns:
        promo = pd.to_numeric(out["promo_days_in_streak"], errors="coerce").fillna(0.0)
        # Soft prefer promo inside early pool without changing the global score column permanently.
        out = out.assign(_early_boost=out["score"].astype(float) * (1.0 + 0.08 * (promo >= 1)))
        return out.sort_values(
            ["date", "store_id", "_early_boost", "est_value_missed", "sku_id"],
            ascending=[True, True, False, False, True],
            kind="mergesort",
        ).drop(columns=["_early_boost"])
    return out.sort_values(
        ["date", "store_id", "score", "est_value_missed", "sku_id"],
        ascending=[True, True, False, False, True],
        kind="mergesort",
    )


def apply_list_strata(
    candidates: pd.DataFrame,
    *,
    k: int,
    strata_cfg: Mapping[str, Any] | None,
    preferred_mask: pd.Series | np.ndarray | None = None,
) -> pd.DataFrame | None:
    """Build a stratified Top-K per store-day from already-scored candidate rows.

    `candidates` must include: date, store_id, sku_id, score, and preferably risk_score /
    est_value_missed / early-gate columns. Returns ranked frame with list_tier in
    {strata_safe, strata_early} or None when strata disabled (caller keeps legacy path).
    """
    cfg = _cfg(strata_cfg)
    if candidates is None or len(candidates) == 0 or not cfg.get("enabled"):
        return None
    if "est_value_missed" not in candidates.columns:
        candidates = candidates.copy()
        candidates["est_value_missed"] = 0.0

    c = candidates.copy()
    c["store_id"] = c["store_id"].astype(str)
    c["sku_id"] = c["sku_id"].astype(str)

    if preferred_mask is None:
        pref = pd.Series(True, index=c.index)
    else:
        pref = pd.Series(np.asarray(preferred_mask), index=c.index).fillna(False)

    safe_n = int(min(cfg["safe_slots"], k))
    early_n = int(min(cfg["early_slots"], max(0, k - safe_n)))
    # If early_slots was larger than remaining budget, safe still wins majority intent.
    if safe_n + early_n < k:
        early_n = k - safe_n  # allow leftover as early-capable backfill budget only via safe later

    early_ok = early_candidate_mask(c, cfg)
    if cfg["early"].get("require_preferred_shelf", True):
        early_ok = early_ok & pref.to_numpy()

    # --- Safe pool: preferred first, then any remaining by score (legacy quality) ---
    safe_pool = c.loc[pref].copy()
    if safe_pool.empty:
        safe_pool = c.copy()
    safe_sorted = safe_pool.sort_values(
        ["date", "store_id", "score", "est_value_missed", "sku_id"],
        ascending=[True, True, False, False, True],
        kind="mergesort",
    )
    safe_sorted["_ord"] = safe_sorted.groupby(["date", "store_id"]).cumcount() + 1
    safe_pick = safe_sorted[safe_sorted["_ord"] <= safe_n].drop(columns=["_ord"])
    safe_pick = safe_pick.copy()
    safe_pick["list_tier"] = "strata_safe"

    taken = set(zip(safe_pick["date"], safe_pick["store_id"], safe_pick["sku_id"], strict=False))

    # --- Early pool: gated, not already taken, and not much weaker than safe tail ---
    early_pool = c.loc[early_ok].copy()
    if len(early_pool):
        keys = list(zip(early_pool["date"], early_pool["store_id"], early_pool["sku_id"], strict=False))
        early_pool = early_pool.loc[[key not in taken for key in keys]]
    ratio = float(cfg["early"].get("min_score_ratio_vs_safe_tail", 0.90))
    ratio = float(np.clip(ratio, 0.0, 1.5))
    if len(early_pool) and len(safe_pick) and ratio > 0:
        safe_tail = safe_pick.groupby(["date", "store_id"], sort=False)["score"].min().rename("_safe_tail")
        early_pool = early_pool.merge(safe_tail, on=["date", "store_id"], how="left")
        floor = pd.to_numeric(early_pool["_safe_tail"], errors="coerce").fillna(0.0) * ratio
        early_pool = early_pool[pd.to_numeric(early_pool["score"], errors="coerce").fillna(-1e18) >= floor].drop(
            columns=["_safe_tail"]
        )
    early_pick = early_pool.iloc[0:0].copy()
    if len(early_pool) and early_n > 0:
        early_sorted = _early_sort_key(early_pool, bool(cfg["early"].get("prefer_promo", True)))
        early_sorted["_ord"] = early_sorted.groupby(["date", "store_id"]).cumcount() + 1
        early_pick = early_sorted[early_sorted["_ord"] <= early_n].drop(columns=["_ord"])
        early_pick = early_pick.copy()
        early_pick["list_tier"] = "strata_early"
        for row in early_pick.itertuples(index=False):
            taken.add((row.date, row.store_id, row.sku_id))

    ranked = pd.concat([safe_pick, early_pick], ignore_index=True) if len(early_pick) else safe_pick

    # --- Backfill to K from remaining preferred (then any), preserving precision bias ---
    have = ranked.groupby(["date", "store_id"]).size() if len(ranked) else pd.Series(dtype=int)
    need = pd.Series(k, index=c.groupby(["date", "store_id"]).size().index, dtype=int)
    if len(have):
        need = (need - have.reindex(need.index, fill_value=0)).clip(lower=0)
    short = need[need > 0]
    if len(short):
        rest = c.copy()
        keys = list(zip(rest["date"], rest["store_id"], rest["sku_id"], strict=False))
        rest = rest.loc[[key not in taken for key in keys]]
        # Prefer shelf-preferred leftovers first.
        rest_pref = rest.loc[pref.reindex(rest.index).fillna(False).to_numpy()]
        rest_other = rest.loc[~pref.reindex(rest.index).fillna(False).to_numpy()]
        fill_parts = []
        for part, tier in ((rest_pref, "strata_backfill"), (rest_other, "strata_fill")):
            if part.empty:
                continue
            part = part.sort_values(
                ["date", "store_id", "score", "est_value_missed", "sku_id"],
                ascending=[True, True, False, False, True],
                kind="mergesort",
            )
            part = part.copy()
            part["_ord"] = part.groupby(["date", "store_id"]).cumcount() + 1
            key = pd.MultiIndex.from_frame(part[["date", "store_id"]])
            allow = key.map(short).fillna(0).astype(int)
            picked = part[part["_ord"].to_numpy() <= allow.to_numpy()].drop(columns=["_ord"])
            if picked.empty:
                continue
            picked = picked.copy()
            picked["list_tier"] = tier
            fill_parts.append(picked)
            # Reduce remaining need
            got = picked.groupby(["date", "store_id"]).size()
            short = (short - got.reindex(short.index, fill_value=0)).clip(lower=0)
            short = short[short > 0]
            if short.empty:
                break
        if fill_parts:
            ranked = pd.concat([ranked] + fill_parts, ignore_index=True)

    # Assign ranks 1..n within store-day: safe first (by score), then early, then backfill.
    tier_order = {"strata_safe": 0, "strata_early": 1, "strata_backfill": 2, "strata_fill": 3}
    ranked = ranked.copy()
    ranked["_tier_ord"] = ranked["list_tier"].map(tier_order).fillna(9).astype(int)
    ranked = ranked.sort_values(
        ["date", "store_id", "_tier_ord", "score", "est_value_missed", "sku_id"],
        ascending=[True, True, True, False, False, True],
        kind="mergesort",
    )
    ranked["rank"] = ranked.groupby(["date", "store_id"]).cumcount() + 1
    ranked = ranked[ranked["rank"] <= k].drop(columns=["_tier_ord"])
    return ranked.reset_index(drop=True)
