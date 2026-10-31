"""Phase 1 — deterministic evidence pack for one store×SKU alert day.

Every item has a stable evidence_id. Snapshot residuals are labeled honestly
(not receipts). No GRN / adjust / transfer rows are ever synthesized.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from src.egi.config import POLICY_VERSION_DEFAULT, egi_cfg

EVIDENCE_TYPES = (
    "alert_field",
    "feature_flag",
    "reason",
    "caveat",
    "series_point",
    "snapshot_residual",
    "audit",
    "ops_status",
    "honesty",
)


def _eid(*parts: Any) -> str:
    return ":".join(str(p) for p in parts if p is not None and str(p) != "")


def _num(v: Any) -> float | None:
    x = pd.to_numeric(v, errors="coerce")
    if pd.isna(x):
        return None
    return float(x)


def _bool(v: Any) -> bool:
    if v is None or (isinstance(v, float) and np.isnan(v)):
        return False
    return bool(v)


def _item(
    *,
    evidence_id: str,
    etype: str,
    label: str,
    value: Any = None,
    date: str | None = None,
    source: str,
    note: str = "",
) -> dict[str, Any]:
    return {
        "evidence_id": evidence_id,
        "type": etype,
        "label": label,
        "value": value,
        "date": date,
        "source": source,
        "note": note,
    }


def compute_snapshot_residuals(series: pd.DataFrame) -> pd.DataFrame:
    """Implied lumped non-sales movement from consecutive on_hand + units_sold.

    residual_t ≈ on_hand_t - on_hand_{t-1} + units_sold_t
    Positive ≈ net inbound-ish; negative ≈ net outbound-ish beyond sales.
    This is NOT a receipt/adjustment record.
    """
    if series is None or len(series) == 0:
        return pd.DataFrame(columns=["date", "on_hand", "units_sold", "residual"])
    s = series.sort_values("date").copy()
    s["date"] = pd.to_datetime(s["date"], errors="coerce")
    oh = pd.to_numeric(s["on_hand"], errors="coerce")
    sold = pd.to_numeric(s.get("units_sold"), errors="coerce").fillna(0.0)
    prev = oh.shift(1)
    residual = oh - prev + sold
    out = pd.DataFrame(
        {
            "date": s["date"],
            "on_hand": oh,
            "units_sold": sold,
            "residual": residual,
        }
    )
    return out


def build_evidence_pack(
    alert_row: pd.Series | dict[str, Any],
    *,
    series: pd.DataFrame | None = None,
    audits: pd.DataFrame | None = None,
    day: pd.Timestamp | str | None = None,
    cfg: dict | None = None,
    dual_pending: bool = False,
    vru_certificate_id: str | None = None,
) -> dict[str, Any]:
    """Build a citation-ready pack. Never invents ledger events."""
    c = egi_cfg(cfg)
    lookback = int(c.get("series_lookback_days", 28))
    resid_thr = float(c.get("residual_highlight_abs", 3.0))
    policy = str(c.get("policy_version") or POLICY_VERSION_DEFAULT)

    def g(key: str, default=None):
        if isinstance(alert_row, pd.Series):
            return alert_row[key] if key in alert_row.index else default
        return alert_row.get(key, default)

    store_id = str(g("store_id", ""))
    sku_id = str(g("sku_id", ""))
    alert_day = pd.Timestamp(day or g("date")).normalize()
    day_s = alert_day.strftime("%Y-%m-%d")

    evidence: list[dict[str, Any]] = []
    honesty = _item(
        evidence_id=_eid("honesty", "no_ledger"),
        etype="honesty",
        label="Pack has no GRN / adjust / return / transfer ledger",
        value=True,
        date=day_s,
        source="docs/EGI.md",
        note="Hypotheses must not claim typed inventory transactions.",
    )
    evidence.append(honesty)

    # --- Alert / feature fields ---
    field_specs = [
        ("on_hand", "System on-hand (EOD)"),
        ("zero_streak", "Zero-sale streak (days)"),
        ("surprise", "Silence surprise"),
        ("expected_units_in_streak", "Expected units during streak"),
        ("peer_ratio_7", "Peer sales ratio (7d)"),
        ("store_zero_share", "Store-wide zero share"),
        ("trend_ratio", "Demand trend ratio"),
        ("stock_unchanged_days", "Stock unchanged days"),
        ("base_rate", "Normal daily sales"),
        ("velocity_band", "Velocity band"),
        ("possible_cause_code", "Cause hint code"),
        ("rank", "List rank"),
        ("risk_score", "Risk / rank score"),
    ]
    for key, label in field_specs:
        val = g(key)
        if val is None or (isinstance(val, float) and np.isnan(val)):
            continue
        if isinstance(val, (float, np.floating)):
            val = round(float(val), 4)
        evidence.append(
            _item(
                evidence_id=_eid("alert", key, day_s),
                etype="alert_field",
                label=label,
                value=val,
                date=day_s,
                source="alerts",
            )
        )

    if _bool(g("receipt_before_streak")):
        evidence.append(
            _item(
                evidence_id=_eid("feat", "receipt_before_streak", day_s),
                etype="feature_flag",
                label="Inferred stock-jump in week before streak",
                value=True,
                date=day_s,
                source="features.inferred_receipt",
                note="Inferred from on_hand jumps — not a GRN/PO receipt record.",
            )
        )

    # Reasons / caveats (split codes if present)
    reasons = str(g("reasons") or "")
    if reasons.strip():
        for i, chunk in enumerate(reasons.split(" | ")):
            code = chunk.split(":")[0].strip() if ":" in chunk else f"REASON_{i}"
            evidence.append(
                _item(
                    evidence_id=_eid("reason", code, day_s, i),
                    etype="reason",
                    label=chunk.strip()[:240],
                    value=code,
                    date=day_s,
                    source="explain.reasons",
                )
            )
    caveats = str(g("caveats") or "")
    if caveats.strip():
        for i, chunk in enumerate(caveats.split(" | ")):
            code = chunk.split(":")[0].strip() if ":" in chunk else f"CAVEAT_{i}"
            evidence.append(
                _item(
                    evidence_id=_eid("caveat", code, day_s, i),
                    etype="caveat",
                    label=chunk.strip()[:240],
                    value=code,
                    date=day_s,
                    source="explain.caveats",
                )
            )

    # --- Series window + residuals ---
    resid_highlights: list[dict[str, Any]] = []
    if series is not None and len(series):
        s = series.copy()
        s["date"] = pd.to_datetime(s["date"], errors="coerce")
        start = alert_day - pd.Timedelta(days=lookback)
        win = s[(s["date"] >= start) & (s["date"] <= alert_day)]
        # Keep a compact trail: last observed sale + last 3 days on_hand
        sold = win[pd.to_numeric(win.get("units_sold"), errors="coerce").fillna(0) > 0]
        if len(sold):
            last_sale = sold.sort_values("date").iloc[-1]
            evidence.append(
                _item(
                    evidence_id=_eid(
                        "series",
                        "last_sale",
                        pd.Timestamp(last_sale["date"]).strftime("%Y-%m-%d"),
                    ),
                    etype="series_point",
                    label="Last observed sale in lookback",
                    value=float(last_sale["units_sold"]),
                    date=pd.Timestamp(last_sale["date"]).strftime("%Y-%m-%d"),
                    source="scored_panel",
                )
            )
        tail = win.sort_values("date").tail(3)
        for _, r in tail.iterrows():
            d = pd.Timestamp(r["date"]).strftime("%Y-%m-%d")
            evidence.append(
                _item(
                    evidence_id=_eid("series", "on_hand", d),
                    etype="series_point",
                    label="System on-hand",
                    value=_num(r.get("on_hand")),
                    date=d,
                    source="scored_panel",
                )
            )

        resid = compute_snapshot_residuals(win)
        big = resid[resid["residual"].abs() >= resid_thr].dropna(subset=["residual"])
        for _, r in big.tail(5).iterrows():
            d = pd.Timestamp(r["date"]).strftime("%Y-%m-%d")
            item = _item(
                evidence_id=_eid("residual", d),
                etype="snapshot_residual",
                label="Snapshot residual (lumped non-sales movement)",
                value=round(float(r["residual"]), 2),
                date=d,
                source="on_hand_delta+sales",
                note="Not a typed receipt/adjustment — pack has no movement ledger.",
            )
            evidence.append(item)
            resid_highlights.append(item)

    # --- Audits ---
    n_audits = 0
    if audits is not None and len(audits):
        a = audits.copy()
        a["store_id"] = a["store_id"].astype(str)
        a["sku_id"] = a["sku_id"].astype(str)
        sub = a[(a["store_id"] == store_id) & (a["sku_id"] == sku_id)]
        if "alert_date" in sub.columns:
            sub = sub.copy()
            sub["_d"] = pd.to_datetime(sub["alert_date"], errors="coerce")
            sub = sub[sub["_d"] <= alert_day].sort_values("_d")
        n_audits = int(len(sub))
        for _, r in sub.tail(5).iterrows():
            aid = r.get("id", n_audits)
            d = str(r.get("alert_date") or "")[:10]
            evidence.append(
                _item(
                    evidence_id=_eid("audit", aid),
                    etype="audit",
                    label=f"Inspection outcome: {r.get('outcome')}",
                    value={
                        "outcome": r.get("outcome"),
                        "units_found": r.get("units_found"),
                        "corrected_on_hand": r.get("corrected_on_hand"),
                    },
                    date=d,
                    source="audit_db",
                )
            )

    if dual_pending:
        evidence.append(
            _item(
                evidence_id=_eid("ops", "dual_pending", day_s),
                etype="ops_status",
                label="Dual-count gate pending",
                value=True,
                date=day_s,
                source="dual_count",
            )
        )
    if vru_certificate_id:
        evidence.append(
            _item(
                evidence_id=_eid("ops", "vru", vru_certificate_id),
                etype="ops_status",
                label="VRU clearance certificate present",
                value=vru_certificate_id,
                date=day_s,
                source="vru",
            )
        )

    ids = [e["evidence_id"] for e in evidence]
    return {
        "day": day_s,
        "store_id": store_id,
        "sku_id": sku_id,
        "policy_version": policy,
        "lookback_days": lookback,
        "evidence": evidence,
        "evidence_ids": ids,
        "n_evidence": len(evidence),
        "n_residual_highlights": len(resid_highlights),
        "n_audits_cited": n_audits,
        "honesty_note": (
            "Evidence is limited to sales/on-hand snapshots, engineered flags, reasons, and ops audits. "
            "No GRN/adjust/transfer ledger — do not invent transaction histories."
        ),
        "affects_ranking": False,
        "affects_submission": False,
    }


def index_evidence(pack: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {str(e["evidence_id"]): e for e in (pack.get("evidence") or [])}
