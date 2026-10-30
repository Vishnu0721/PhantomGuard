"""P5 / E4 — Closed-loop audit labels (manual promote only).

Exports reviewed CONFIRMED / false-alert rows for a FUTURE train as extras.
Never auto-retrains. Same leakage rule as training_labels_path: train split only.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd

from .audit_service import CONFIRMED, NOT_PHANTOM, AuditStore


def build_audit_training_frame(audits: pd.DataFrame) -> pd.DataFrame:
    """Latest audit per key → is_phantom label for reviewed outcomes only."""
    if audits is None or len(audits) == 0:
        return pd.DataFrame(columns=["date", "store_id", "sku_id", "is_phantom", "outcome", "source"])
    df = audits.copy()
    if "id" in df.columns:
        df = df.sort_values("id").groupby(
            ["alert_date", "store_id", "sku_id"], as_index=False
        ).tail(1)
    keep = df[df["outcome"].isin(CONFIRMED | NOT_PHANTOM)].copy()
    if keep.empty:
        return pd.DataFrame(columns=["date", "store_id", "sku_id", "is_phantom", "outcome", "source"])
    keep["date"] = pd.to_datetime(keep["alert_date"])
    keep["store_id"] = keep["store_id"].astype(str)
    keep["sku_id"] = keep["sku_id"].astype(str)
    keep["is_phantom"] = keep["outcome"].isin(CONFIRMED).astype(int)
    keep["source"] = "physical_inspection"
    return keep[["date", "store_id", "sku_id", "is_phantom", "outcome", "source"]]


def promote_audit_labels(
    store: AuditStore,
    *,
    out_path: Path,
    min_rows: int = 30,
) -> dict[str, Any]:
    """Write CSV for optional merge into training_labels. Refuses tiny samples."""
    frame = build_audit_training_frame(store.all())
    n = len(frame)
    if n < int(min_rows):
        return {
            "ok": False,
            "n_rows": n,
            "min_rows": int(min_rows),
            "message": f"Need ≥{min_rows} reviewed audits before promoting (have {n}).",
        }
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_csv(out_path, index=False)
    return {
        "ok": True,
        "n_rows": n,
        "n_positive": int(frame["is_phantom"].sum()),
        "path": str(out_path),
        "note": "Wire as training extras on train split only after human review of the CSV.",
    }
