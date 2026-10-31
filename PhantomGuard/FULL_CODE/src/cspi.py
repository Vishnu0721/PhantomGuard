"""Cross-Store Phantom Intelligence (CSPI) — Phase 1.

Display / ops only. Builds chain-level investigation candidates from existing
``supply_alerts`` + panel peer silence. Does **not** change ranking, Top-20
export, or ``scored_panel`` scores.

No supplier/DC/batch entities in the TalentAP pack — hypotheses are inferred
from peer silence, promo co-occurrence, and frozen-stock patterns only.
"""

from __future__ import annotations

from typing import Any

import pandas as pd

from .ranking import CHAIN_PEER_MAX

HYP_PEER_SILENCE = "PEER_SILENCE"
HYP_PROMO = "PROMO_COINCIDENCE"
HYP_INVENTORY_SYNC = "INVENTORY_SYNC_SUSPECT"
HYP_NOTE = (
    "Supplier / DC / goods-receipt batch are not in the challenge pack. "
    "Hypotheses use peer silence, promo flags, and frozen on-hand patterns only."
)

DEFAULT_MIN_STORES = 3


def _cfg_cspi(cfg: dict | None) -> dict:
    innov = (cfg or {}).get("innovations") or {}
    return dict(innov.get("cspi") or {})


def cspi_enabled(cfg: dict | None) -> bool:
    c = _cfg_cspi(cfg)
    return bool(c.get("enabled", True)) and bool(c.get("affects_submission", False) is False)


def build_cspi_candidates(
    supply: pd.DataFrame,
    *,
    day: pd.Timestamp | str,
    min_stores: int = DEFAULT_MIN_STORES,
    max_peer_ratio: float = CHAIN_PEER_MAX,
) -> pd.DataFrame:
    """Filter supply_alerts for one business day into CSPI candidate rows."""
    cols = [
        "date",
        "sku_id",
        "product_name",
        "category",
        "n_stores",
        "peer_ratio_7",
        "score",
    ]
    empty = pd.DataFrame(columns=cols + ["cspi_id", "hypotheses", "hypothesis_note"])
    if supply is None or supply.empty:
        return empty
    s = supply.copy()
    s["date"] = pd.to_datetime(s["date"])
    day = pd.Timestamp(day).normalize()
    s = s[s["date"] == day]
    if s.empty:
        return empty
    s["sku_id"] = s["sku_id"].astype(str)
    s["n_stores"] = pd.to_numeric(s["n_stores"], errors="coerce")
    s["peer_ratio_7"] = pd.to_numeric(s["peer_ratio_7"], errors="coerce")
    s["score"] = pd.to_numeric(s.get("score"), errors="coerce")
    keep = (s["n_stores"] >= int(min_stores)) & s["peer_ratio_7"].notna() & (s["peer_ratio_7"] < float(max_peer_ratio))
    out = s.loc[keep].copy()
    if out.empty:
        return empty
    out["cspi_id"] = [f"CSPI-{day.strftime('%Y%m%d')}-{sku}" for sku in out["sku_id"].astype(str)]
    out["hypotheses"] = HYP_PEER_SILENCE
    out["hypothesis_note"] = HYP_NOTE
    return out.sort_values(
        ["n_stores", "score", "sku_id"], ascending=[False, False, True], kind="mergesort"
    ).reset_index(drop=True)


def enrich_hypotheses(
    candidates: pd.DataFrame,
    member_frames: dict[str, pd.DataFrame],
) -> pd.DataFrame:
    """Add promo / inventory-sync tags from per-SKU member rows (panel or alerts)."""
    if candidates is None or candidates.empty:
        return candidates
    out = candidates.copy()
    tags: list[str] = []
    for r in out.itertuples(index=False):
        sku = str(r.sku_id)
        hyp = [HYP_PEER_SILENCE]
        mem = member_frames.get(sku)
        if mem is not None and len(mem):
            promo_col = (
                "promo_flag"
                if "promo_flag" in mem.columns
                else ("promo_days_in_streak" if "promo_days_in_streak" in mem.columns else None)
            )
            if promo_col:
                pv = pd.to_numeric(mem[promo_col], errors="coerce")
                if (pv.fillna(0) > 0).mean() >= 0.5:
                    hyp.append(HYP_PROMO)
            frozen = None
            if "stock_unchanged_days" in mem.columns:
                frozen = pd.to_numeric(mem["stock_unchanged_days"], errors="coerce")
            if frozen is not None and (frozen.fillna(0) >= 7).mean() >= 0.5:
                hyp.append(HYP_INVENTORY_SYNC)
        tags.append(", ".join(hyp))
    out["hypotheses"] = tags
    out["hypothesis_note"] = HYP_NOTE
    return out


def load_member_stores_for_sku_day(
    panel: pd.DataFrame | None,
    *,
    day: pd.Timestamp | str,
    sku_id: str,
    max_peer_ratio: float = CHAIN_PEER_MAX,
) -> pd.DataFrame:
    """Stores where this SKU is a quiet candidate that day (chain members)."""
    need = ["date", "store_id", "sku_id", "candidate", "peer_ratio_7"]
    empty = pd.DataFrame(
        columns=need + ["store_name", "on_hand", "units_sold", "promo_flag", "stock_unchanged_days", "zero_streak"]
    )
    if panel is None or panel.empty:
        return empty
    day = pd.Timestamp(day).normalize()
    p = panel
    if "date" not in p.columns:
        return empty
    m = (pd.to_datetime(p["date"]) == day) & (p["sku_id"].astype(str) == str(sku_id))
    if "candidate" in p.columns:
        m &= p["candidate"].fillna(False)
    peer = pd.to_numeric(p["peer_ratio_7"], errors="coerce") if "peer_ratio_7" in p.columns else None
    if peer is not None:
        m &= peer.notna() & (peer < float(max_peer_ratio))
    cols = [c for c in empty.columns if c in p.columns]
    out = p.loc[m, cols].copy()
    if out.empty:
        return empty.iloc[0:0]
    out["store_id"] = out["store_id"].astype(str)
    out["sku_id"] = out["sku_id"].astype(str)
    return out.reset_index(drop=True)


def summarize_cspi_day(candidates: pd.DataFrame) -> dict[str, Any]:
    if candidates is None or candidates.empty:
        return {"available": False, "n_cases": 0, "note": "No chain-level candidates for this day."}
    return {
        "available": True,
        "n_cases": int(len(candidates)),
        "median_stores": float(pd.to_numeric(candidates["n_stores"], errors="coerce").median()),
        "note": HYP_NOTE,
    }
