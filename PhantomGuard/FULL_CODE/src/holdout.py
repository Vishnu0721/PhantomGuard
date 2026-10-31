"""WP3.1 — Holdout design among non-critical eligible SKUs.

Assigns a stable treatment/control arm so ops can claim lift only with a
comparison group. Never withholds urgent / high-rank / already-confirmed items.

Does not change ranking scores or submission rows — display / analytics only.
"""

from __future__ import annotations

import hashlib
from typing import Any

import numpy as np
import pandas as pd

ARM_TREATMENT = "treatment"
ARM_CONTROL = "control"
ARM_EXCLUDED = "excluded"  # urgent / confirmed — always treated operationally


def _stable_unit(store_id: str, sku_id: str, salt: str) -> float:
    """Deterministic [0, 1) hash so arms do not flip day to day."""
    material = f"{salt}|{store_id}|{sku_id}".encode()
    digest = hashlib.sha256(material).hexdigest()
    return int(digest[:12], 16) / float(16**12)


def assign_holdout_arm(
    store_id: str,
    sku_id: str,
    *,
    salt: str,
    holdout_share: float,
    excluded: bool,
) -> str:
    if excluded:
        return ARM_EXCLUDED
    share = max(0.0, min(0.5, float(holdout_share)))  # cap 50% control
    u = _stable_unit(str(store_id), str(sku_id), salt)
    return ARM_CONTROL if u < share else ARM_TREATMENT


def tag_holdout_arms(
    alerts: pd.DataFrame,
    *,
    salt: str = "phantomguard-holdout-v1",
    holdout_share: float = 0.10,
    urgent_rank_max: int = 5,
    confirmed_keys: set[tuple[str, str]] | None = None,
) -> pd.DataFrame:
    """Add `holdout_arm` column. Excludes top ranks and previously confirmed SKUs."""
    if alerts is None or alerts.empty:
        out = alerts.copy() if alerts is not None else pd.DataFrame()
        if "holdout_arm" not in out.columns:
            out["holdout_arm"] = []
        return out
    out = alerts.copy()
    confirmed = confirmed_keys or set()
    rank_col = "alert_rank" if "alert_rank" in out.columns else ("rank" if "rank" in out.columns else None)
    ranks = pd.to_numeric(out[rank_col], errors="coerce") if rank_col else pd.Series(np.nan, index=out.index)
    store = out["store_id"].astype(str).to_numpy()
    sku = out["sku_id"].astype(str).to_numpy()
    rank_vals = ranks.to_numpy()
    arms: list[str] = []
    for i in range(len(out)):
        sid, sk = store[i], sku[i]
        rv = rank_vals[i]
        urgent = bool(np.isfinite(rv) and int(rv) <= int(urgent_rank_max))
        excluded = urgent or ((sid, sk) in confirmed)
        arms.append(
            assign_holdout_arm(
                sid,
                sk,
                salt=salt,
                holdout_share=holdout_share,
                excluded=excluded,
            )
        )
    out["holdout_arm"] = arms
    return out


def holdout_summary(alerts: pd.DataFrame) -> dict[str, Any]:
    if alerts is None or alerts.empty or "holdout_arm" not in alerts.columns:
        return {"available": False, "n": 0}
    vc = alerts["holdout_arm"].value_counts().to_dict()
    return {
        "available": True,
        "n": int(len(alerts)),
        "treatment": int(vc.get(ARM_TREATMENT, 0)),
        "control": int(vc.get(ARM_CONTROL, 0)),
        "excluded": int(vc.get(ARM_EXCLUDED, 0)),
        "note": "Control arm is eligible for lift comparison; excluded always get floor action.",
    }
