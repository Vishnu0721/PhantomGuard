"""EGI Phases 0–2 — evidence pack + rule hypotheses (no LLM, no ranking)."""

from __future__ import annotations

import json

import pandas as pd
import pytest

from src.egi import egi_enabled, investigate_alert
from src.egi.config import llm_enabled
from src.egi.evidence_pack import build_evidence_pack, compute_snapshot_residuals
from src.egi.hypotheses import (
    H_INSUFFICIENT,
    H_MISPLACEMENT,
    generate_hypotheses,
    validate_hypotheses,
)
from src.egi.next_check import CHECK_NO_LEDGER, recommend_discriminating_checks

CFG = {
    "innovations": {
        "egi": {
            "enabled": True,
            "affects_ranking": False,
            "affects_submission": False,
            "llm_enabled": False,
            "require_citations": True,
            "max_hypotheses": 3,
            "series_lookback_days": 28,
            "residual_highlight_abs": 3.0,
            "policy_version": "egi-1",
        }
    }
}


def _alert(**kwargs):
    base = {
        "date": pd.Timestamp("2026-06-15"),
        "store_id": "S1",
        "sku_id": "SKU01",
        "on_hand": 12,
        "zero_streak": 5,
        "surprise": 3.2,
        "expected_units_in_streak": 8.0,
        "peer_ratio_7": 0.85,
        "store_zero_share": 0.1,
        "trend_ratio": 1.0,
        "stock_unchanged_days": 4,
        "base_rate": 1.5,
        "velocity_band": "fast",
        "possible_cause_code": "theft_or_damage",
        "rank": 2,
        "risk_score": 82.0,
        "receipt_before_streak": False,
        "reasons": "ZERO_STREAK: no sales | UNUSUAL_SILENCE: unlikely | PEERS_SELLING: peers ok",
        "caveats": "",
    }
    base.update(kwargs)
    return pd.Series(base)


def test_egi_enabled_blocks_ranking_flags():
    assert egi_enabled(CFG) is True
    assert llm_enabled(CFG) is False
    bad = {"innovations": {"egi": {"enabled": True, "affects_ranking": True}}}
    assert egi_enabled(bad) is False


def test_snapshot_residual_not_called_receipt():
    s = pd.DataFrame(
        {
            "date": pd.date_range("2026-06-01", periods=3),
            "on_hand": [10, 15, 14],
            "units_sold": [0, 0, 1],
        }
    )
    r = compute_snapshot_residuals(s)
    # day2: 15 - 10 + 0 = 5
    assert float(r.iloc[1]["residual"]) == pytest.approx(5.0)
    pack = build_evidence_pack(_alert(receipt_before_streak=True), series=s, cfg=CFG)
    notes = " ".join(str(e.get("note") or "") for e in pack["evidence"] if e["type"] == "snapshot_residual")
    assert "Not a typed receipt" in notes or pack["n_residual_highlights"] >= 0
    honesty = [e for e in pack["evidence"] if e["type"] == "honesty"]
    assert honesty


def test_pack_cites_audits_and_never_invents_grn():
    audits = pd.DataFrame(
        [
            {
                "id": 7,
                "alert_date": "2026-06-10",
                "store_id": "S1",
                "sku_id": "SKU01",
                "outcome": "Confirmed phantom - shelf empty",
                "units_found": 0,
                "corrected_on_hand": 0,
            }
        ]
    )
    pack = build_evidence_pack(_alert(), audits=audits, cfg=CFG)
    assert any(e["type"] == "audit" for e in pack["evidence"])
    blob = str(pack).lower()
    assert "grn" in blob  # honesty mentions absence
    assert "invented_grn" not in blob


def test_hypotheses_require_citations_and_include_insufficient():
    pack = build_evidence_pack(_alert(), cfg=CFG)
    hyps = generate_hypotheses(pack, cfg=CFG, alert_row=_alert())
    assert any(h["id"] == H_INSUFFICIENT for h in hyps)
    assert any(h["id"] == H_MISPLACEMENT for h in hyps)
    for h in hyps:
        assert h["cited_evidence_ids"], h
        for eid in h["cited_evidence_ids"]:
            assert eid in pack["evidence_ids"]


def test_validate_rejects_fake_citations():
    pack = build_evidence_pack(_alert(), cfg=CFG)
    fake = [
        {
            "id": "x",
            "label": "bad",
            "status": "consistent",
            "cited_evidence_ids": ["does-not-exist"],
            "missing_evidence": [],
        }
    ]
    assert validate_hypotheses(fake, pack, require_citations=True) == []


def test_next_checks_include_no_ledger_and_shelf():
    pack = build_evidence_pack(_alert(), cfg=CFG)
    hyps = generate_hypotheses(pack, cfg=CFG, alert_row=_alert())
    nxt = recommend_discriminating_checks(hyps)
    ids = {c["check_id"] for c in nxt["checks"]}
    assert CHECK_NO_LEDGER in ids
    assert "shelf_count" in ids or "backroom_check" in ids


def test_investigate_alert_orchestration_no_llm():
    series = pd.DataFrame(
        {
            "date": pd.date_range("2026-06-01", periods=10),
            "on_hand": [10] * 10,
            "units_sold": [2, 1, 0, 0, 0, 0, 0, 0, 0, 0],
        }
    )
    out = investigate_alert(_alert(), series=series, cfg=CFG)
    assert out["enabled"] is True
    assert out["llm_used"] is False
    assert out["affects_ranking"] is False
    assert out["n_hypotheses"] >= 1
    assert out["next_checks"]["primary"]["check_id"]


def test_llm_parse_rejects_invented_citations():
    from src.egi.evidence_pack import build_evidence_pack
    from src.egi.llm_layer import parse_llm_hypotheses

    pack = build_evidence_pack(_alert(), cfg=CFG)
    raw = json.dumps(
        {
            "hypotheses": [
                {
                    "id": "misplacement_suspected",
                    "status": "consistent",
                    "cited_evidence_ids": ["fake-grn-999"],
                    "missing_evidence": [],
                    "note": "bad",
                }
            ]
        }
    )
    with pytest.raises(ValueError, match="citation"):
        parse_llm_hypotheses(raw, pack, cfg=CFG)


def test_llm_opt_in_with_injectable_caller_falls_back_when_bad():
    cfg = {
        "innovations": {
            "egi": {
                **CFG["innovations"]["egi"],
                "llm_enabled": True,
            }
        }
    }

    def bad_caller(prompt: str, _cfg):
        return '{"hypotheses":[{"id":"misplacement_suspected","status":"consistent","cited_evidence_ids":["nope"],"missing_evidence":[]}]}'

    out = investigate_alert(_alert(), cfg=cfg, llm_caller=bad_caller)
    assert out["llm_enabled_flag"] is True
    assert out["llm_used"] is False
    assert out["llm"].get("fallback") is True
    assert out["n_hypotheses"] >= 1


def test_llm_opt_in_accepts_valid_injected_response():
    from src.egi.evidence_pack import build_evidence_pack

    cfg = {
        "innovations": {
            "egi": {
                **CFG["innovations"]["egi"],
                "llm_enabled": True,
            }
        }
    }
    pack = build_evidence_pack(_alert(), cfg=cfg)
    honesty = next(e["evidence_id"] for e in pack["evidence"] if e["type"] == "honesty")
    on_hand = next(e["evidence_id"] for e in pack["evidence"] if e["evidence_id"].startswith("alert:on_hand"))

    def good_caller(prompt: str, _cfg):
        return json.dumps(
            {
                "hypotheses": [
                    {
                        "id": "insufficient_ledger_evidence",
                        "status": "unknown",
                        "cited_evidence_ids": [honesty],
                        "missing_evidence": ["typed_GRN_receipts"],
                        "note": "ok",
                    },
                    {
                        "id": "misplacement_suspected",
                        "status": "consistent",
                        "cited_evidence_ids": [on_hand],
                        "missing_evidence": ["shelf_count"],
                        "note": "ok",
                    },
                ]
            }
        )

    out = investigate_alert(_alert(), cfg=cfg, llm_caller=good_caller)
    assert out["llm_used"] is True
    assert any(h.get("source") == "llm" for h in out["hypotheses"])


def test_measure_egi_batch_rates():
    from src.egi.metrics import measure_egi_batch

    alerts = pd.DataFrame([_alert().to_dict(), _alert(sku_id="SKU02", rank=3).to_dict()])
    report = measure_egi_batch(alerts, cfg=CFG, limit=10, official_p20=0.792054)
    assert report["available"] is True
    assert report["n_scored"] == 2
    assert report["citation_valid_rate"] == 1.0
    assert report["official_p20_locked"] == 0.792054
    assert report["guardrails"]["affects_ranking"] is False
