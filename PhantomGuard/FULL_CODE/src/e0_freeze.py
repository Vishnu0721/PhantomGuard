"""Phase 1 — Freeze and protect E0 shortlists / artifacts.

Never overwrites models/shipped/. Snapshots go under models/e0_freeze/ and reports/e0_freeze/.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd

from .evaluation import precision_at_rank_cutoffs


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            block = fh.read(1024 * 1024)
            if not block:
                break
            h.update(block)
    return h.hexdigest()


def dump_shortlist(
    alerts: pd.DataFrame,
    *,
    max_rank: int,
    start: str | None = None,
    end: str | None = None,
) -> pd.DataFrame:
    """Exact SKU membership for ranks 1..max_rank per store-day."""
    a = alerts.copy()
    a["date"] = pd.to_datetime(a["date"])
    a["store_id"] = a["store_id"].astype(str)
    a["sku_id"] = a["sku_id"].astype(str)
    a["rank"] = pd.to_numeric(a["rank"], errors="coerce")
    if start:
        a = a[a["date"] >= pd.Timestamp(start)]
    if end:
        a = a[a["date"] <= pd.Timestamp(end)]
    a = a[a["rank"].notna() & (a["rank"] <= int(max_rank))]
    cols = ["date", "store_id", "sku_id", "rank"]
    for c in ("risk_score", "score", "product_name", "reasons", "short_reason"):
        if c in a.columns:
            cols.append(c)
    return a[cols].sort_values(["date", "store_id", "rank"]).reset_index(drop=True)


def shortlist_membership_key(frame: pd.DataFrame, *, max_rank: int) -> dict[str, tuple[str, ...]]:
    """Map store-day → ordered SKU tuple for ranks 1..max_rank."""
    f = frame.copy()
    f["date"] = pd.to_datetime(f["date"]).dt.strftime("%Y-%m-%d")
    f["rank"] = pd.to_numeric(f["rank"], errors="coerce")
    f = f[f["rank"].notna() & (f["rank"] <= int(max_rank))]
    out: dict[str, tuple[str, ...]] = {}
    for (d, s), g in f.groupby(["date", "store_id"], sort=True):
        ordered = tuple(g.sort_values("rank")["sku_id"].astype(str).tolist())
        out[f"{d}|{s}"] = ordered
    return out


def compare_shortlist_membership(
    baseline: pd.DataFrame,
    candidate: pd.DataFrame,
    *,
    max_rank: int = 8,
) -> dict[str, Any]:
    """Automated Top-K membership + order comparison (Phase 1 / Phase 7 gate)."""
    b = shortlist_membership_key(baseline, max_rank=max_rank)
    c = shortlist_membership_key(candidate, max_rank=max_rank)
    keys = sorted(set(b) | set(c))
    same_set = 0
    same_order = 0
    jaccards: list[float] = []
    changed: list[dict[str, Any]] = []
    for k in keys:
        sb, sc = set(b.get(k, ())), set(c.get(k, ()))
        if not sb and not sc:
            continue
        inter = len(sb & sc)
        union = len(sb | sc) or 1
        j = inter / union
        jaccards.append(j)
        if sb == sc:
            same_set += 1
        if b.get(k) == c.get(k):
            same_order += 1
        else:
            if len(changed) < 50:
                changed.append(
                    {
                        "store_day": k,
                        "baseline": list(b.get(k, ())),
                        "candidate": list(c.get(k, ())),
                        "jaccard": round(j, 4),
                    }
                )
    n = len(keys) or 1
    return {
        "max_rank": int(max_rank),
        "n_store_days": len(keys),
        "share_same_set": same_set / n,
        "share_same_order": same_order / n,
        "mean_jaccard": float(sum(jaccards) / len(jaccards)) if jaccards else float("nan"),
        "unchanged_order": same_order == len(keys),
        "sample_changes": changed,
    }


def freeze_e0_bundle(
    *,
    project_root: Path,
    alerts: pd.DataFrame,
    truth: pd.DataFrame,
    shipped_dir: Path,
    scores: dict[str, Any],
    window_start: str = "2026-06-04",
    window_end: str = "2026-09-02",
) -> dict[str, Any]:
    """Write immutable E0 snapshot (never touches models/shipped in-place overwrite of training)."""
    root = Path(project_root)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    out_models = root / "models" / "e0_freeze" / stamp
    out_reports = root / "reports" / "e0_freeze" / stamp
    out_models.mkdir(parents=True, exist_ok=True)
    out_reports.mkdir(parents=True, exist_ok=True)

    copied = []
    if shipped_dir.exists():
        for name in ("supervised.pkl", "demand_state.pkl", "ship_meta.json"):
            src = shipped_dir / name
            if src.exists():
                dst = out_models / name
                shutil.copy2(src, dst)
                copied.append({"path": str(dst.relative_to(root)), "sha256": _sha256_file(dst)})

    top5 = dump_shortlist(alerts, max_rank=5, start=window_start, end=window_end)
    top8 = dump_shortlist(alerts, max_rank=8, start=window_start, end=window_end)
    top20 = dump_shortlist(alerts, max_rank=20, start=window_start, end=window_end)
    top5.to_csv(out_reports / "e0_top5_skus.csv", index=False)
    top8.to_csv(out_reports / "e0_top8_skus.csv", index=False)
    top20.to_csv(out_reports / "e0_top20_skus.csv", index=False)

    # Restrict shortlist metrics to truth stores (official spirit)
    a = alerts.copy()
    a["date"] = pd.to_datetime(a["date"])
    a = a[(a["date"] >= pd.Timestamp(window_start)) & (a["date"] <= pd.Timestamp(window_end))]
    t = truth.copy()
    t["date"] = pd.to_datetime(t["date"])
    for c in ("store_id", "sku_id"):
        a[c] = a[c].astype(str)
        t[c] = t[c].astype(str)
    if "label_type" in t.columns:
        t = t[t["label_type"].astype(str).isin(["phantom", "misplaced"])]
    shortlist = precision_at_rank_cutoffs(a, t, cutoffs=(5, 8, 20))

    manifest = {
        "experiment_id": "E0",
        "frozen_at": datetime.now(UTC).replace(microsecond=0).isoformat(),
        "window": {"start": window_start, "end": window_end},
        "official_primary_score": scores.get("primary_score"),
        "shortlist_precision_local": shortlist,
        "n_top5_rows": int(len(top5)),
        "n_top8_rows": int(len(top8)),
        "n_top20_rows": int(len(top20)),
        "copied_artifacts": copied,
        "paths": {
            "models": str(out_models.relative_to(root)).replace("\\", "/"),
            "reports": str(out_reports.relative_to(root)).replace("\\", "/"),
            "top8_csv": "e0_top8_skus.csv",
        },
        "note": "Immutable freeze. Never overwrite models/shipped from this folder blindly.",
    }
    (out_reports / "e0_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    # Stable "latest" pointers (copy manifest only)
    latest = root / "reports" / "e0_freeze" / "LATEST"
    latest.mkdir(parents=True, exist_ok=True)
    shutil.copy2(out_reports / "e0_manifest.json", latest / "e0_manifest.json")
    shutil.copy2(out_reports / "e0_top8_skus.csv", latest / "e0_top8_skus.csv")
    shutil.copy2(out_reports / "e0_top5_skus.csv", latest / "e0_top5_skus.csv")
    shutil.copy2(out_reports / "e0_top20_skus.csv", latest / "e0_top20_skus.csv")
    return manifest
