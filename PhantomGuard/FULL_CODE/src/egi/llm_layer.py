"""Phase 3 — optional LLM hypothesis editor (default OFF).

Hard rules:
- Never invent GRN/adjust/transfer evidence ids.
- Every cited id must exist in the evidence pack (validated after parse).
- On any failure → return None so caller keeps rule hypotheses.
- No ranking / submission side effects.
"""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Callable

from src.egi.config import egi_cfg, llm_enabled
from src.egi.hypotheses import (
    HYPOTHESIS_LABELS,
    STATUS_CONSISTENT,
    STATUS_UNKNOWN,
    STATUS_WEAK,
    validate_hypotheses,
)

ALLOWED_STATUS = {STATUS_CONSISTENT, STATUS_WEAK, STATUS_UNKNOWN, "contradicted"}
ALLOWED_IDS = set(HYPOTHESIS_LABELS.keys())

# Injectable for unit tests (no network).
LlmCaller = Callable[[str, dict[str, Any]], str]


def _api_key() -> str | None:
    return (
        os.environ.get("PHANTOMGUARD_EGI_LLM_API_KEY")
        or os.environ.get("OPENAI_API_KEY")
        or None
    )


def _endpoint(cfg: dict | None) -> str:
    c = egi_cfg(cfg)
    return str(
        c.get("llm_endpoint")
        or os.environ.get("PHANTOMGUARD_EGI_LLM_ENDPOINT")
        or "https://api.openai.com/v1/chat/completions"
    )


def _model(cfg: dict | None) -> str:
    c = egi_cfg(cfg)
    return str(c.get("llm_model") or os.environ.get("PHANTOMGUARD_EGI_LLM_MODEL") or "gpt-4o-mini")


def build_llm_prompt(pack: dict[str, Any], *, max_hypotheses: int = 3) -> str:
    allowed = sorted(ALLOWED_IDS)
    evidence_slim = [
        {
            "evidence_id": e.get("evidence_id"),
            "type": e.get("type"),
            "label": e.get("label"),
            "value": e.get("value"),
            "note": e.get("note"),
        }
        for e in (pack.get("evidence") or [])
    ]
    return (
        "You are PhantomGuard EGI. Propose competing inventory hypotheses ONLY from the evidence pack.\n"
        "Rules:\n"
        "- Cite only evidence_id values that appear in the pack.\n"
        "- Do NOT invent GRN, PO, adjustment, return, or transfer records.\n"
        "- Snapshot residuals are NOT receipts.\n"
        "- Always include insufficient_ledger_evidence if the pack has honesty evidence.\n"
        f"- Return at most {max_hypotheses} hypotheses.\n"
        f"- hypothesis id must be one of: {allowed}\n"
        "- status one of: consistent, weak, contradicted, unknown\n"
        "Respond with JSON only:\n"
        '{"hypotheses":[{"id":"...","status":"...","cited_evidence_ids":["..."],'
        '"missing_evidence":["..."],"note":"..."}]}\n\n'
        f"EVIDENCE_PACK:\n{json.dumps(evidence_slim, default=str)}"
    )


def _default_http_caller(prompt: str, cfg: dict | None) -> str:
    key = _api_key()
    if not key:
        raise RuntimeError("No LLM API key (PHANTOMGUARD_EGI_LLM_API_KEY / OPENAI_API_KEY)")
    body = {
        "model": _model(cfg),
        "temperature": 0.1,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": "Return valid JSON only. Never invent ledger events."},
            {"role": "user", "content": prompt},
        ],
    }
    req = urllib.request.Request(
        _endpoint(cfg),
        data=json.dumps(body).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {key}",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=45) as resp:  # noqa: S310 — explicit HTTPS API endpoint
        raw = json.loads(resp.read().decode("utf-8"))
    return str(raw["choices"][0]["message"]["content"])


def _extract_json(text: str) -> dict[str, Any]:
    text = (text or "").strip()
    if not text:
        raise ValueError("empty LLM response")
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\{[\s\S]*\}", text)
        if not m:
            raise
        return json.loads(m.group(0))


def parse_llm_hypotheses(raw_text: str, pack: dict[str, Any], *, cfg: dict | None = None) -> list[dict[str, Any]]:
    blob = _extract_json(raw_text)
    rows = blob.get("hypotheses") if isinstance(blob, dict) else None
    if not isinstance(rows, list):
        raise ValueError("LLM JSON missing hypotheses list")
    max_h = int(egi_cfg(cfg).get("max_hypotheses", 3))
    out: list[dict[str, Any]] = []
    for row in rows[:max_h]:
        if not isinstance(row, dict):
            continue
        hid = str(row.get("id") or "").strip()
        if hid not in ALLOWED_IDS:
            continue
        status = str(row.get("status") or STATUS_WEAK).strip().lower()
        if status not in ALLOWED_STATUS:
            status = STATUS_WEAK
        cites = [str(x) for x in (row.get("cited_evidence_ids") or []) if x]
        missing = [str(x) for x in (row.get("missing_evidence") or []) if x]
        out.append(
            {
                "id": hid,
                "label": HYPOTHESIS_LABELS[hid],
                "status": status,
                "cited_evidence_ids": cites,
                "missing_evidence": missing,
                "note": str(row.get("note") or "")[:300],
                "source": "llm",
            }
        )
    require = bool(egi_cfg(cfg).get("require_citations", True))
    validated = validate_hypotheses(out, pack, require_citations=require)
    if not validated:
        raise ValueError("LLM hypotheses failed citation validation")
    return validated


def append_llm_log(path: str | Path | None, record: dict[str, Any]) -> None:
    if path is None:
        return
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, default=str) + "\n")


def maybe_llm_hypotheses(
    pack: dict[str, Any],
    *,
    cfg: dict | None = None,
    caller: LlmCaller | None = None,
    log_path: str | Path | None = None,
) -> dict[str, Any]:
    """Try LLM; return {ok, hypotheses?, error?, skipped?}."""
    if not llm_enabled(cfg):
        return {"ok": False, "skipped": True, "reason": "llm_enabled false"}
    if caller is None and not _api_key():
        return {"ok": False, "skipped": True, "reason": "no_api_key"}

    prompt = build_llm_prompt(pack, max_hypotheses=int(egi_cfg(cfg).get("max_hypotheses", 3)))
    call = caller or (lambda p, c: _default_http_caller(p, c))
    try:
        raw = call(prompt, cfg)
        hyps = parse_llm_hypotheses(raw, pack, cfg=cfg)
        rec = {
            "at": datetime.now(UTC).replace(microsecond=0).isoformat(),
            "ok": True,
            "n_hypotheses": len(hyps),
            "store_id": pack.get("store_id"),
            "sku_id": pack.get("sku_id"),
            "day": pack.get("day"),
        }
        append_llm_log(log_path, rec)
        return {"ok": True, "hypotheses": hyps, "raw_preview": (raw or "")[:500]}
    except (urllib.error.URLError, TimeoutError, KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
        append_llm_log(
            log_path,
            {
                "at": datetime.now(UTC).replace(microsecond=0).isoformat(),
                "ok": False,
                "error": str(exc)[:300],
                "store_id": pack.get("store_id"),
                "sku_id": pack.get("sku_id"),
                "day": pack.get("day"),
            },
        )
        return {"ok": False, "error": str(exc)}
