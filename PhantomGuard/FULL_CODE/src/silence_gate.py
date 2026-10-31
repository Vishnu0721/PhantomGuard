"""Store-silence / closure-pad ranking helpers (P1–P4 toward higher P@20).

Priority levers (from locked pre-70 error map):
  P1 — demote store-wide silence rows when better open-store candidates exist
  P2 — cap how many closure-pad style slots a store-day may keep
  P3 — open-day velocity-normalized silence score for fill ranking
  P4 — soft peer trust when the local store is silent (peers may also be closed)

These helpers are **score-only / list surgery**. They do not retrain models.
Enable via ranking.silence_gate in config, or call from surgery scripts.
Default off so pre70_lock / official lists stay untouched until a KEEP promote.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import numpy as np
import pandas as pd

from .ranking import STORE_SILENT_SHARE

DEFAULTS: dict[str, Any] = {
    "enabled": False,
    "protect_k": 8,
    "top_k": 20,
    # P1 — treat store as silent at/above this share of fast SKUs with zero sales.
    # Note: on the locked pre-70 panel store_zero_share rarely reaches 0.7; pad days are
    # mostly detected via list_tier=closure_pad (see pad_day_protect_k).
    "silent_share_threshold": STORE_SILENT_SHARE,
    # Soft demote silent-store candidate scores (not a hard ban)
    "silent_score_mult": 0.55,
    # Fill ranking: raw | silence_adjusted | risk_x_surprise | risk_x_base_rate
    "fill_score_mode": "silence_adjusted",
    "surprise_fill_power": 1.0,
    "base_rate_fill_power": 0.5,
    "base_rate_fill_floor": 0.25,
    # P2 — max rows allowed that look like closure pads / extreme silence after fill
    "max_pad_slots": 4,
    # On store-days whose original alerts are mostly closure_pad, do not freeze pad head
    # (those Top-8 are budget fillers, not high-precision hits).
    "pad_day_protect_k": 0,
    "pad_day_frac_threshold": 0.9,
    # P3 — boost open-store rows with long silence vs normal sell rate
    # Surgery: enabled→0.7889 KEEP vs locked but below protect8 0.7921 — default off.
    "open_silence_boost": {
        "enabled": False,
        "min_streak": 3,
        "min_base_rate": 0.5,
        "score_mult": 1.15,
        "max_mult": 1.30,
    },
    # P3b — demote very short zeros (gated; first surgery pass KILLED at 0.7858)
    "short_streak_demote": {
        "enabled": False,
        "max_streak": 2,
        "score_mult": 0.82,
        "max_surprise": 0.55,
    },
    # P3c — conditioned short-zero demote (joint evidence; blind short demote KILLED)
    # Demote only when short streak looks like quiet noise: low surprise, quiet peers,
    # and low expected units in streak (true early phantoms usually have higher demand).
    "conditioned_short_zero": {
        "enabled": False,
        "max_streak": 2,
        "max_surprise": 0.55,
        "max_peer_ratio": 0.85,
        "max_expected_units_in_streak": 1.5,
        "score_mult": 0.78,
    },
    # P4 — when local store is silent, soften double-penalize from dead peers
    "peer_on_silent_store": {
        "enabled": True,
        "silent_share_threshold": STORE_SILENT_SHARE,
        "peer_ratio_floor": 0.5,
    },
}


def _cfg(block: Mapping[str, Any] | None) -> dict[str, Any]:
    out = {**DEFAULTS, **(block or {})}
    for nest in (
        "open_silence_boost",
        "short_streak_demote",
        "conditioned_short_zero",
        "peer_on_silent_store",
    ):
        base = dict(DEFAULTS[nest])
        user = (block or {}).get(nest) if isinstance((block or {}).get(nest), dict) else {}
        out[nest] = {**base, **(user or {})}
    return out


def store_silent_mask(df: pd.DataFrame, *, threshold: float = STORE_SILENT_SHARE) -> np.ndarray:
    """True when store looks closed/silent.

    Prefer list_tier / STORE_CLOSED_PAD when present (actual pad rows). Fall back to
    store_zero_share threshold (often inactive on current panel calibration).
    """
    n = len(df)
    out = np.zeros(n, dtype=bool)
    if "list_tier" in df.columns:
        out |= df["list_tier"].astype(str).eq("closure_pad").to_numpy()
    for col in ("reasons", "reason_codes"):
        if col in df.columns:
            out |= df[col].astype(str).str.contains("STORE_CLOSED_PAD", na=False).to_numpy()
    if "store_zero_share" in df.columns:
        share = pd.to_numeric(df["store_zero_share"], errors="coerce").to_numpy(dtype=float)
        out |= np.isfinite(share) & (share >= float(threshold))
    return out


def pad_store_day_keys(
    alerts: pd.DataFrame,
    *,
    frac_threshold: float = 0.9,
) -> set[tuple]:
    """Store-days where original Top-K alerts are mostly closure pads."""
    if alerts is None or alerts.empty:
        return set()
    a = alerts.copy()
    if "list_tier" not in a.columns and "reasons" not in a.columns:
        return set()
    a["date"] = pd.to_datetime(a["date"])
    a["store_id"] = a["store_id"].astype(str)
    a = a.assign(_pad=store_silent_mask(a))
    g = a.groupby(["date", "store_id"])["_pad"].mean()
    return {(pd.Timestamp(d), str(s)) for (d, s), v in g.items() if float(v) >= float(frac_threshold)}


def open_day_silence_strength(df: pd.DataFrame) -> np.ndarray:
    """Higher = longer silence relative to normal demand (open-day phantom signal)."""
    n = len(df)
    streak = (
        pd.to_numeric(df["zero_streak"], errors="coerce").to_numpy(dtype=float)
        if "zero_streak" in df.columns
        else np.full(n, np.nan)
    )
    base = (
        pd.to_numeric(df["base_rate"], errors="coerce").to_numpy(dtype=float)
        if "base_rate" in df.columns
        else np.full(n, np.nan)
    )
    # expected days between sales ≈ 1/base_rate; strength = streak / that interval
    with np.errstate(divide="ignore", invalid="ignore"):
        interval = np.where(np.isfinite(base) & (base > 1e-6), 1.0 / base, np.nan)
        strength = np.where(np.isfinite(interval) & (interval > 0), streak / interval, np.nan)
    return strength


def apply_fill_score_adjustments(df: pd.DataFrame, silence_cfg: Mapping[str, Any] | None) -> pd.DataFrame:
    """Return copy with risk_score adjusted for silence-aware fill ranking."""
    cfg = _cfg(silence_cfg)
    out = df.copy()
    if "risk_score" not in out.columns:
        if "score" in out.columns:
            out["risk_score"] = pd.to_numeric(out["score"], errors="coerce")
        else:
            return out
    mode = str(cfg.get("fill_score_mode") or "silence_adjusted")
    score = pd.to_numeric(out["risk_score"], errors="coerce").to_numpy(dtype=float)
    if mode == "raw":
        out["silence_score_mult"] = 1.0
        return out
    if mode == "risk_x_surprise" and "surprise" in out.columns:
        surpr = pd.to_numeric(out["surprise"], errors="coerce").to_numpy(dtype=float)
        power = float(cfg.get("surprise_fill_power", 1.0))
        # floor surprise so zeros do not wipe score; clip wild values
        surpr_f = np.where(np.isfinite(surpr), np.clip(surpr, 0.05, 5.0), 1.0)
        out["risk_score"] = score * np.power(surpr_f, power)
        out["score"] = out["risk_score"]
        out["silence_score_mult"] = np.divide(
            out["risk_score"].to_numpy(dtype=float),
            np.where(np.isfinite(score) & (score != 0), score, 1.0),
        )
        return out
    if mode == "risk_x_base_rate" and "base_rate" in out.columns:
        base = pd.to_numeric(out["base_rate"], errors="coerce").to_numpy(dtype=float)
        power = float(cfg.get("base_rate_fill_power", 0.5))
        floor = float(cfg.get("base_rate_fill_floor", 0.25))
        base_f = np.where(np.isfinite(base), np.clip(base, 0.0, 20.0), 0.0)
        out["risk_score"] = score * np.power(floor + base_f, power)
        out["score"] = out["risk_score"]
        out["silence_score_mult"] = np.divide(
            out["risk_score"].to_numpy(dtype=float),
            np.where(np.isfinite(score) & (score != 0), score, 1.0),
        )
        return out
    mult = np.ones(len(out), dtype=float)

    silent = store_silent_mask(out, threshold=float(cfg["silent_share_threshold"]))
    mult = np.where(silent, mult * float(cfg["silent_score_mult"]), mult)

    boost = cfg.get("open_silence_boost") or {}
    if boost.get("enabled"):
        strength = open_day_silence_strength(out)
        streak = (
            pd.to_numeric(out["zero_streak"], errors="coerce").to_numpy(dtype=float)
            if "zero_streak" in out.columns
            else np.zeros(len(out))
        )
        base = (
            pd.to_numeric(out["base_rate"], errors="coerce").to_numpy(dtype=float)
            if "base_rate" in out.columns
            else np.zeros(len(out))
        )
        hit = (
            (~silent)
            & np.isfinite(strength)
            & (streak >= float(boost.get("min_streak", 3)))
            & np.isfinite(base)
            & (base >= float(boost.get("min_base_rate", 0.5)))
        )
        bmult = float(np.clip(float(boost.get("score_mult", 1.15)), 1.0, float(boost.get("max_mult", 1.30))))
        # scale boost gently with strength (cap)
        scale = np.clip(strength / 4.0, 0.0, 1.0)
        mult = np.where(hit, mult * (1.0 + (bmult - 1.0) * scale), mult)

    short = cfg.get("short_streak_demote") or {}
    if short.get("enabled") and "zero_streak" in out.columns:
        streak = pd.to_numeric(out["zero_streak"], errors="coerce").to_numpy(dtype=float)
        surprise = (
            pd.to_numeric(out["surprise"], errors="coerce").to_numpy(dtype=float)
            if "surprise" in out.columns
            else np.full(len(out), np.nan)
        )
        max_s = float(short.get("max_surprise", 0.55))
        low_surprise = (~np.isfinite(surprise)) | (surprise <= max_s)
        hit_short = (~silent) & np.isfinite(streak) & (streak <= float(short.get("max_streak", 2))) & low_surprise
        mult = np.where(hit_short, mult * float(short.get("score_mult", 0.82)), mult)

    cond = cfg.get("conditioned_short_zero") or {}
    if cond.get("enabled") and "zero_streak" in out.columns:
        streak = pd.to_numeric(out["zero_streak"], errors="coerce").to_numpy(dtype=float)
        surprise = (
            pd.to_numeric(out["surprise"], errors="coerce").to_numpy(dtype=float)
            if "surprise" in out.columns
            else np.full(len(out), np.nan)
        )
        peer = (
            pd.to_numeric(out["peer_ratio_7"], errors="coerce").to_numpy(dtype=float)
            if "peer_ratio_7" in out.columns
            else np.full(len(out), np.nan)
        )
        exp_u = (
            pd.to_numeric(out["expected_units_in_streak"], errors="coerce").to_numpy(dtype=float)
            if "expected_units_in_streak" in out.columns
            else np.full(len(out), np.nan)
        )
        max_s = float(cond.get("max_surprise", 0.55))
        max_peer = float(cond.get("max_peer_ratio", 0.85))
        max_exp = float(cond.get("max_expected_units_in_streak", 1.5))
        low_surprise = (~np.isfinite(surprise)) | (surprise <= max_s)
        quiet_peers = (~np.isfinite(peer)) | (peer <= max_peer)
        low_expected = (~np.isfinite(exp_u)) | (exp_u <= max_exp)
        hit_cond = (
            (~silent)
            & np.isfinite(streak)
            & (streak <= float(cond.get("max_streak", 2)))
            & low_surprise
            & quiet_peers
            & low_expected
        )
        mult = np.where(hit_cond, mult * float(cond.get("score_mult", 0.78)), mult)

    peer_cfg = cfg.get("peer_on_silent_store") or {}
    if peer_cfg.get("enabled") and "peer_ratio_7" in out.columns:
        # Soften extreme-low peer ratios on silent stores (chain signal unreliable if peers closed too)
        peer = pd.to_numeric(out["peer_ratio_7"], errors="coerce").to_numpy(dtype=float)
        floor = float(peer_cfg.get("peer_ratio_floor", 0.5))
        # When silent and peer looks "dead", nudge score up slightly (avoid double-penalize)
        dead_peer = silent & np.isfinite(peer) & (peer < floor)
        mult = np.where(dead_peer, mult * 1.05, mult)

    out["risk_score"] = score * mult
    out["score"] = out["risk_score"]
    out["silence_score_mult"] = mult
    return out


def build_silence_aware_top_k(
    alerts: pd.DataFrame,
    candidates: pd.DataFrame,
    silence_cfg: Mapping[str, Any] | None = None,
) -> pd.DataFrame:
    """Protect head from `alerts`, refill tail from silence-adjusted `candidates`, cap pads.

    - Ranks 1..protect_k: frozen membership from alerts (order preserved).
    - Ranks protect_k+1..top_k: best adjusted candidates excluding protected SKUs.
    - Among the final list, if more than max_pad_slots rows are store-silent, drop the
      worst silent rows and try to replace from remaining open candidates; if none,
      leave short rather than flooding with silence pads (evaluate still /20).
    """
    cfg = _cfg(silence_cfg)
    protect_k_default = int(cfg["protect_k"])
    top_k = int(cfg["top_k"])
    max_pad = int(cfg["max_pad_slots"])
    thr = float(cfg["silent_share_threshold"])
    pad_protect_k = int(cfg.get("pad_day_protect_k", 0))
    pad_keys = pad_store_day_keys(alerts, frac_threshold=float(cfg.get("pad_day_frac_threshold", 0.9)))

    a = alerts.copy()
    a["date"] = pd.to_datetime(a["date"])
    a["store_id"] = a["store_id"].astype(str)
    a["sku_id"] = a["sku_id"].astype(str)
    a["rank"] = pd.to_numeric(a["rank"], errors="coerce")

    c = apply_fill_score_adjustments(candidates, cfg)
    c["date"] = pd.to_datetime(c["date"])
    c["store_id"] = c["store_id"].astype(str)
    c["sku_id"] = c["sku_id"].astype(str)

    rows: list[pd.DataFrame] = []
    keys = set(zip(a.loc[a["rank"].notna(), "date"], a.loc[a["rank"].notna(), "store_id"], strict=False)) | set(
        zip(c["date"], c["store_id"], strict=False)
    )
    for date, store in sorted(keys, key=lambda x: (str(x[0]), x[1])):
        is_pad_day = (pd.Timestamp(date), str(store)) in pad_keys
        day_alerts = a[(a["date"] == date) & (a["store_id"] == store)]
        pool_all = c[(c["date"] == date) & (c["store_id"] == store)].copy()
        # Only unfreeze pad head when we can rebuild a full Top-K from scores
        protect_k = pad_protect_k if (is_pad_day and len(pool_all) >= int(top_k)) else protect_k_default
        h = day_alerts[day_alerts["rank"].notna() & (day_alerts["rank"] <= protect_k)].sort_values("rank")
        protected = set(h["sku_id"].tolist())
        pool = pool_all[~pool_all["sku_id"].isin(protected)].copy()
        pool = pool.sort_values("risk_score", ascending=False)

        need = int(top_k) - len(h)
        # Prefer non-silent fill first, then silent up to remaining
        silent = store_silent_mask(pool, threshold=thr)
        open_pool = pool.loc[~silent]
        silent_pool = pool.loc[silent]
        take_open = open_pool.head(max(need, 0))
        still = max(need - len(take_open), 0)
        # P2: silent/pad fill capped
        take_silent = silent_pool.head(min(still, max(0, max_pad)))
        tail = pd.concat([take_open, take_silent], ignore_index=True, sort=False)

        h = h.copy()
        if len(h):
            h["rank"] = range(1, len(h) + 1)
            h["list_source"] = "protected_head"
        if len(tail):
            tail = tail.copy()
            tail["rank"] = range(len(h) + 1, len(h) + 1 + len(tail))
            tail["list_source"] = np.where(
                store_silent_mask(tail, threshold=thr),
                "silence_fill",
                "open_fill",
            )
            if "reasons" not in tail.columns:
                tail["reasons"] = "silence_aware_fill"
            part = pd.concat([h, tail], ignore_index=True, sort=False) if len(h) else tail
        else:
            part = h

        if part is None or len(part) == 0:
            continue

        # Cap silent rows in the *whole* list (never drop protected head ranks ≤ protect_k)
        part_silent = store_silent_mask(part, threshold=thr)
        n_silent = int(part_silent.sum())
        if n_silent > max_pad and protect_k > 0:
            silent_rows = part.loc[part_silent & (part["rank"] > protect_k)].sort_values(
                "risk_score",
                ascending=True,
                na_position="first",
            )
            drop_n = n_silent - max_pad
            drop_ids = set(silent_rows.head(drop_n)["sku_id"].tolist())
            if drop_ids:
                part = part[~part["sku_id"].isin(drop_ids)].copy()
                used = set(part["sku_id"])
                extra = open_pool[~open_pool["sku_id"].isin(used | protected)].head(drop_n)
                if len(extra):
                    extra = extra.copy()
                    extra["list_source"] = "open_fill_replace"
                    extra["reasons"] = "silence_pad_cap_replace"
                    part = pd.concat([part, extra], ignore_index=True, sort=False)
                part = part.copy()
                part["rank"] = range(1, len(part) + 1)
        elif len(part):
            part = part.copy()
            part["rank"] = range(1, len(part) + 1)

        rows.append(part)

    if not rows:
        return pd.DataFrame()
    out = pd.concat(rows, ignore_index=True, sort=False)
    return out.sort_values(["date", "store_id", "rank"], kind="mergesort").reset_index(drop=True)
