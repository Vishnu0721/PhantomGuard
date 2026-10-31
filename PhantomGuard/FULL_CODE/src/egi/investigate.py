"""Orchestrate EGI Phase 1–3 for one alert (read-only)."""

from __future__ import annotations

from typing import Any

import pandas as pd

from src.egi.config import POLICY_VERSION_DEFAULT, egi_cfg, egi_enabled, llm_enabled
from src.egi.evidence_pack import build_evidence_pack
from src.egi.hypotheses import generate_hypotheses
from src.egi.llm_layer import maybe_llm_hypotheses
from src.egi.next_check import recommend_discriminating_checks


def investigate_alert(
    alert_row: pd.Series | dict[str, Any],
    *,
    series: pd.DataFrame | None = None,
    audits: pd.DataFrame | None = None,
    day: pd.Timestamp | str | None = None,
    cfg: dict | None = None,
    dual_pending: bool = False,
    vru_certificate_id: str | None = None,
    llm_caller: Any | None = None,
    llm_log_path: str | None = None,
) -> dict[str, Any]:
    """Return evidence pack + hypotheses + discriminating checks.

    Rules always run. Optional LLM (Phase 3) may replace hypotheses only when
    `llm_enabled` and validation passes; otherwise rules are kept.
    """
    c = egi_cfg(cfg)
    policy = str(c.get("policy_version") or POLICY_VERSION_DEFAULT)
    if not egi_enabled(cfg):
        return {
            "enabled": False,
            "policy_version": policy,
            "note": "EGI disabled in config (or affects_* hard-block).",
            "affects_ranking": False,
            "affects_submission": False,
        }

    pack = build_evidence_pack(
        alert_row,
        series=series,
        audits=audits,
        day=day,
        cfg=cfg,
        dual_pending=dual_pending,
        vru_certificate_id=vru_certificate_id,
    )
    rule_hyps = generate_hypotheses(pack, cfg=cfg, alert_row=alert_row)
    hypotheses = rule_hyps
    llm_meta: dict[str, Any] = {"used": False, "enabled_flag": llm_enabled(cfg)}

    if llm_enabled(cfg):
        llm_out = maybe_llm_hypotheses(
            pack,
            cfg=cfg,
            caller=llm_caller,
            log_path=llm_log_path,
        )
        llm_meta.update({k: v for k, v in llm_out.items() if k != "hypotheses"})
        if llm_out.get("ok") and llm_out.get("hypotheses"):
            hypotheses = llm_out["hypotheses"]
            llm_meta["used"] = True
            llm_meta["fallback"] = False
        else:
            llm_meta["fallback"] = True
            llm_meta["fallback_to"] = "rules"

    checks = recommend_discriminating_checks(hypotheses, dual_pending=dual_pending)

    return {
        "enabled": True,
        "policy_version": policy,
        "llm_used": bool(llm_meta.get("used")),
        "llm_enabled_flag": llm_enabled(cfg),
        "llm": llm_meta,
        "pack": pack,
        "hypotheses": hypotheses,
        "rule_hypotheses": rule_hyps,
        "n_hypotheses": len(hypotheses),
        "next_checks": checks,
        "honesty_note": pack.get("honesty_note"),
        "affects_ranking": False,
        "affects_submission": False,
    }
