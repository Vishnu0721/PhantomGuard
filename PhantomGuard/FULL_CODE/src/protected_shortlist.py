"""Phase 6–7 — Protected E0 Top-8 + fill remaining slots from a new ranking.

Within each store-day:
  ranks 1..protect_k  → frozen from baseline (membership + order)
  ranks protect_k+1..k → best remaining candidates from `new_ranked` excluding protected SKUs
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd

from .e0_freeze import compare_shortlist_membership


def maybe_apply_protected_shortlist(
    alerts: pd.DataFrame,
    cfg: dict,
    *,
    root: Path | None = None,
) -> tuple[pd.DataFrame, dict[str, Any] | None]:
    """If ranking.protected_shortlist.enabled, merge frozen head; else return alerts unchanged."""
    ps = (cfg.get("ranking") or {}).get("protected_shortlist") or {}
    if not bool(ps.get("enabled")):
        return alerts, None
    protect_k = int(ps.get("protect_k", 8))
    k = int((cfg.get("ranking") or {}).get("top_k", 20))
    csv_path = Path(ps.get("baseline_top8_csv") or "reports/e0_freeze/LATEST/e0_top8_skus.csv")
    if root is not None and not csv_path.is_absolute():
        csv_path = Path(root) / csv_path
    if not csv_path.exists():
        raise FileNotFoundError(
            f"protected_shortlist enabled but baseline missing: {csv_path}. Run scripts/freeze_e0_snapshot.py first."
        )
    base = pd.read_csv(csv_path)
    merged = merge_protected_shortlist(base, alerts, k=k, protect_k=protect_k)
    gate = assert_head_unchanged(base, merged, protect_k=protect_k)
    if not gate.get("pass"):
        raise RuntimeError(f"Protected Top-{protect_k} membership gate failed: {gate}")
    return merged, gate


def merge_protected_shortlist(
    baseline_top: pd.DataFrame,
    new_ranked: pd.DataFrame,
    *,
    k: int = 20,
    protect_k: int = 8,
) -> pd.DataFrame:
    """Return a Top-k list with protected head from baseline."""
    if protect_k < 0 or protect_k > k:
        raise ValueError("protect_k must be in [0, k]")
    b = baseline_top.copy()
    n = new_ranked.copy()
    for df in (b, n):
        df["date"] = pd.to_datetime(df["date"])
        df["store_id"] = df["store_id"].astype(str)
        df["sku_id"] = df["sku_id"].astype(str)
        if "rank" in df.columns:
            df["rank"] = pd.to_numeric(df["rank"], errors="coerce")

    b = b[b["rank"].notna() & (b["rank"] <= protect_k)]
    # Prefer new list's columns; head rows taken from baseline join onto new attrs when possible
    rows: list[pd.DataFrame] = []
    keys = set(zip(b["date"], b["store_id"], strict=False)) | set(zip(n["date"], n["store_id"], strict=False))
    for date, store in sorted(keys, key=lambda x: (str(x[0]), x[1])):
        head = b[(b["date"] == date) & (b["store_id"] == store)].sort_values("rank")
        protected = set(head["sku_id"].tolist())
        tail_src = n[(n["date"] == date) & (n["store_id"] == store)].sort_values("rank")
        tail_src = tail_src[~tail_src["sku_id"].isin(protected)]
        need = int(k) - len(head)
        tail = tail_src.head(max(need, 0)).copy()
        head = head.copy()
        head["list_source"] = "e0_protected"
        # re-number head 1..protect
        head["rank"] = range(1, len(head) + 1)
        if len(tail):
            tail = tail.copy()
            tail["list_source"] = "new_fill"
            start = len(head) + 1
            tail["rank"] = range(start, start + len(tail))
            part = pd.concat([head, tail], ignore_index=True, sort=False)
        else:
            part = head
        rows.append(part)
    if not rows:
        return pd.DataFrame()
    out = pd.concat(rows, ignore_index=True, sort=False)
    return out.sort_values(["date", "store_id", "rank"]).reset_index(drop=True)


def assert_head_unchanged(
    baseline_top: pd.DataFrame,
    merged: pd.DataFrame,
    *,
    protect_k: int = 8,
) -> dict[str, Any]:
    """Gate for Phase 7: Top-protect_k set and order must match baseline."""
    cmp = compare_shortlist_membership(baseline_top, merged, max_rank=protect_k)
    cmp["pass"] = bool(cmp.get("unchanged_order"))
    return cmp
