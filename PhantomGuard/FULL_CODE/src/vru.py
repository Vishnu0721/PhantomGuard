"""Verified Replenishment Unlock (VRU) — clearance certificates (ops-only).

Issues a policy-gated Clearance Certificate after confirmed inspection + dual-count
rules. The certificate alone may authorize adjustment proposals and replenishment
unlock packets. Never rewrites Top-20 / official_score_dev / LightGBM.
"""

from __future__ import annotations

import hashlib
import json
import secrets
import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from src.audit_service import CONFIRMED
from src.dual_count import requires_dual_count

STATUS_ISSUED = "issued"
STATUS_EXPIRED = "expired"
STATUS_REVOKED = "revoked"
STATUS_CONSUMED = "consumed"
CERT_STATUSES = (STATUS_ISSUED, STATUS_EXPIRED, STATUS_REVOKED, STATUS_CONSUMED)

CAUSE_CODES = (
    "SHELF_EMPTY_PHANTOM",
    "MISPLACEMENT_SUSPECTED",
    "DAMAGE_OR_EXPIRED",
    "RECEIVING_ERROR_SUSPECTED",
    "UNRECORDED_SHRINK",
    "OTHER",
)

VRU_SCHEMA = """
CREATE TABLE IF NOT EXISTS clearance_certificates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    certificate_id TEXT NOT NULL UNIQUE,
    audit_id INTEGER,
    dual_gate_id INTEGER,
    adjustment_proposal_id INTEGER,
    alert_date TEXT NOT NULL,
    store_id TEXT NOT NULL,
    sku_id TEXT NOT NULL,
    system_on_hand REAL,
    units_found REAL,
    corrected_on_hand REAL,
    final_count REAL,
    gap_rupees REAL,
    cause_code TEXT NOT NULL,
    backroom_checked INTEGER NOT NULL,
    outcome TEXT,
    inspector_user_id TEXT,
    inspector_name TEXT,
    policy_version TEXT NOT NULL,
    replenishment_eligible INTEGER NOT NULL,
    status TEXT NOT NULL,
    evidence_hash TEXT NOT NULL,
    created_at TEXT NOT NULL,
    valid_until TEXT NOT NULL,
    consumed_at TEXT,
    revoked_at TEXT,
    revoke_note TEXT,
    unlock_packet_json TEXT
);
CREATE INDEX IF NOT EXISTS ix_vru_store ON clearance_certificates(store_id, status);
CREATE INDEX IF NOT EXISTS ix_vru_sku ON clearance_certificates(alert_date, store_id, sku_id);
CREATE INDEX IF NOT EXISTS ix_vru_status ON clearance_certificates(status, created_at);
"""

POLICY_VERSION_DEFAULT = "vru-1"


def _utc_now() -> datetime:
    return datetime.now(UTC).replace(microsecond=0)


def _utc_iso(dt: datetime | None = None) -> str:
    return (dt or _utc_now()).isoformat()


def vru_cfg(cfg: dict | None) -> dict[str, Any]:
    innov = (cfg or {}).get("innovations") or {}
    return dict(innov.get("vru") or {})


def vru_enabled(cfg: dict | None) -> bool:
    c = vru_cfg(cfg)
    if not bool(c.get("enabled", False)):
        return False
    # Hard: never allow ranking/submission mutation via this module
    if bool(c.get("affects_ranking", False)) or bool(c.get("affects_submission", False)):
        return False
    return True


def _dual_threshold(cfg: dict | None, vru: dict[str, Any]) -> float:
    ops = (cfg or {}).get("ops") or {}
    raw = vru.get("require_dual_if_gap_rupees")
    if raw is None:
        return float(ops.get("dual_count_gap_rupees", 5000))
    return float(raw)


def evaluate_clearance_eligibility(
    *,
    outcome: str | None,
    units_found: int | float | None,
    corrected_on_hand: int | float | None,
    gap_rupees: float | None,
    dual_cleared: bool,
    cause_code: str | None,
    backroom_checked: bool,
    cfg: dict | None = None,
) -> dict[str, Any]:
    """Return {ok, missing[], notes} without writing DB."""
    vru = vru_cfg(cfg)
    missing: list[str] = []
    if not vru_enabled(cfg):
        return {"ok": False, "missing": ["vru_disabled"], "notes": "VRU off in config"}

    if bool(vru.get("require_confirmed_outcome", True)):
        if outcome not in CONFIRMED:
            missing.append("confirmed_outcome")

    has_count = units_found is not None or corrected_on_hand is not None
    if bool(vru.get("require_physical_count", True)) and not has_count:
        missing.append("physical_count")

    thr = _dual_threshold(cfg, vru)
    if requires_dual_count(gap_rupees, threshold=thr) and not dual_cleared:
        missing.append("dual_count_pending")

    if bool(vru.get("require_cause_code", True)):
        code = (cause_code or "").strip()
        if not code or code not in CAUSE_CODES:
            missing.append("cause_code")

    if bool(vru.get("require_backroom_checked", True)) and not bool(backroom_checked):
        missing.append("backroom_checked")

    return {
        "ok": len(missing) == 0,
        "missing": missing,
        "dual_threshold_rupees": thr,
        "policy_version": str(vru.get("policy_version") or POLICY_VERSION_DEFAULT),
    }


def _evidence_hash(payload: dict[str, Any]) -> str:
    blob = json.dumps(payload, sort_keys=True, default=str)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:32]


def build_unlock_packet(cert: dict[str, Any]) -> dict[str, Any]:
    """ERP-facing packet — stub only; no live mutation."""
    return {
        "action": "POST /inventory/replenishment-unlock",
        "live": False,
        "certificate_id": cert.get("certificate_id"),
        "alert_date": cert.get("alert_date"),
        "store_id": cert.get("store_id"),
        "sku_id": cert.get("sku_id"),
        "system_on_hand": cert.get("system_on_hand"),
        "final_count": cert.get("final_count"),
        "proposed_on_hand": cert.get("final_count"),
        "cause_code": cert.get("cause_code"),
        "replenishment_eligible": bool(cert.get("replenishment_eligible")),
        "evidence_hash": cert.get("evidence_hash"),
        "valid_until": cert.get("valid_until"),
        "policy_version": cert.get("policy_version"),
        "note": "VRU stub packet — apply only after human adjustment approval; no live ERP.",
    }


class ClearanceCertificateStore:
    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._conn()) as con:
            con.executescript(VRU_SCHEMA)
            con.commit()

    def _conn(self) -> sqlite3.Connection:
        con = sqlite3.connect(self.db_path, timeout=30)
        con.row_factory = sqlite3.Row
        try:
            con.execute("PRAGMA journal_mode=WAL")
        except sqlite3.Error:
            pass
        return con

    def issue(
        self,
        *,
        audit_id: int | None,
        dual_gate_id: int | None,
        alert_date: str,
        store_id: str,
        sku_id: str,
        system_on_hand: float | None,
        units_found: float | None,
        corrected_on_hand: float | None,
        gap_rupees: float | None,
        cause_code: str,
        backroom_checked: bool,
        outcome: str | None,
        inspector_user_id: str | None,
        inspector_name: str | None,
        cfg: dict | None = None,
        adjustment_proposal_id: int | None = None,
    ) -> dict[str, Any]:
        vru = vru_cfg(cfg)
        # Caller must only issue after dual_store.is_cleared(...); dual treated as cleared here.
        elig = evaluate_clearance_eligibility(
            outcome=outcome,
            units_found=units_found,
            corrected_on_hand=corrected_on_hand,
            gap_rupees=gap_rupees,
            dual_cleared=True,
            cause_code=cause_code,
            backroom_checked=backroom_checked,
            cfg=cfg,
        )
        if not elig["ok"]:
            raise ValueError(f"VRU eligibility failed: {elig['missing']}")

        final_count = corrected_on_hand if corrected_on_hand is not None else units_found
        now = _utc_now()
        ttl = int(vru.get("certificate_ttl_hours", 48))
        valid_until = now + timedelta(hours=ttl)
        policy_version = str(vru.get("policy_version") or POLICY_VERSION_DEFAULT)
        stamp = now.strftime("%Y%m%dT%H%M%SZ")
        # Short nonce avoids UNIQUE collisions when two certs issue in the same second.
        certificate_id = f"VRU-{store_id}-{sku_id}-{stamp}-{audit_id or 0}-{secrets.token_hex(3)}"

        evidence = {
            "certificate_id": certificate_id,
            "alert_date": str(alert_date)[:10],
            "store_id": str(store_id),
            "sku_id": str(sku_id),
            "system_on_hand": system_on_hand,
            "final_count": final_count,
            "cause_code": cause_code,
            "backroom_checked": bool(backroom_checked),
            "outcome": outcome,
            "audit_id": audit_id,
            "policy_version": policy_version,
        }
        eh = _evidence_hash(evidence)
        row_draft = {
            **evidence,
            "evidence_hash": eh,
            "replenishment_eligible": True,
            "valid_until": _utc_iso(valid_until),
            "units_found": units_found,
            "corrected_on_hand": corrected_on_hand,
            "gap_rupees": gap_rupees,
        }
        packet = build_unlock_packet(row_draft)

        with closing(self._conn()) as con:
            con.execute(
                "INSERT INTO clearance_certificates ("
                "certificate_id, audit_id, dual_gate_id, adjustment_proposal_id, alert_date, store_id, sku_id, "
                "system_on_hand, units_found, corrected_on_hand, final_count, gap_rupees, cause_code, "
                "backroom_checked, outcome, inspector_user_id, inspector_name, policy_version, "
                "replenishment_eligible, status, evidence_hash, created_at, valid_until, unlock_packet_json"
                ") VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    certificate_id,
                    audit_id,
                    dual_gate_id,
                    adjustment_proposal_id,
                    str(alert_date)[:10],
                    str(store_id),
                    str(sku_id),
                    system_on_hand,
                    units_found,
                    corrected_on_hand,
                    final_count,
                    gap_rupees,
                    str(cause_code),
                    1 if backroom_checked else 0,
                    outcome,
                    inspector_user_id,
                    (inspector_name or "")[:120],
                    policy_version,
                    1,
                    STATUS_ISSUED,
                    eh,
                    _utc_iso(now),
                    _utc_iso(valid_until),
                    json.dumps(packet),
                ),
            )
            con.commit()
        cert = self.get_by_certificate_id(certificate_id)
        assert cert is not None
        return cert

    def attach_proposal(self, certificate_id: str, proposal_id: int) -> None:
        with closing(self._conn()) as con:
            con.execute(
                "UPDATE clearance_certificates SET adjustment_proposal_id=? WHERE certificate_id=?",
                (int(proposal_id), str(certificate_id)),
            )
            con.commit()

    def get_by_certificate_id(self, certificate_id: str) -> dict[str, Any] | None:
        with closing(self._conn()) as con:
            row = con.execute(
                "SELECT * FROM clearance_certificates WHERE certificate_id=?",
                (str(certificate_id),),
            ).fetchone()
            return dict(row) if row else None

    def get(self, cert_pk: int) -> dict[str, Any] | None:
        with closing(self._conn()) as con:
            row = con.execute(
                "SELECT * FROM clearance_certificates WHERE id=?",
                (int(cert_pk),),
            ).fetchone()
            return dict(row) if row else None

    def latest_for(self, alert_date: str, store_id: str, sku_id: str) -> dict[str, Any] | None:
        with closing(self._conn()) as con:
            row = con.execute(
                "SELECT * FROM clearance_certificates WHERE alert_date=? AND store_id=? AND sku_id=? "
                "ORDER BY id DESC LIMIT 1",
                (str(alert_date)[:10], str(store_id), str(sku_id)),
            ).fetchone()
            return dict(row) if row else None

    def list_recent(
        self,
        *,
        store_ids: list[str] | None = None,
        status: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        self.expire_stale()
        with closing(self._conn()) as con:
            clauses = ["1=1"]
            params: list[Any] = []
            if store_ids is not None:
                if not store_ids:
                    return []
                ph = ",".join("?" * len(store_ids))
                clauses.append(f"store_id IN ({ph})")
                params.extend(str(s) for s in store_ids)
            if status:
                clauses.append("status=?")
                params.append(str(status))
            params.append(int(limit))
            rows = con.execute(
                f"SELECT * FROM clearance_certificates WHERE {' AND '.join(clauses)} "
                "ORDER BY id DESC LIMIT ?",
                params,
            ).fetchall()
            return [dict(r) for r in rows]

    def expire_stale(self) -> int:
        now = _utc_iso()
        with closing(self._conn()) as con:
            cur = con.execute(
                "UPDATE clearance_certificates SET status=? WHERE status=? AND valid_until < ?",
                (STATUS_EXPIRED, STATUS_ISSUED, now),
            )
            con.commit()
            return int(cur.rowcount or 0)

    def consume(self, certificate_id: str, *, note: str = "") -> dict[str, Any]:
        self.expire_stale()
        with closing(self._conn()) as con:
            row = con.execute(
                "SELECT * FROM clearance_certificates WHERE certificate_id=?",
                (str(certificate_id),),
            ).fetchone()
            if row is None:
                raise ValueError("Certificate not found")
            if row["status"] != STATUS_ISSUED:
                raise ValueError(f"Certificate not issuable for consume (status={row['status']})")
            if str(row["valid_until"]) < _utc_iso():
                con.execute(
                    "UPDATE clearance_certificates SET status=? WHERE certificate_id=?",
                    (STATUS_EXPIRED, str(certificate_id)),
                )
                con.commit()
                raise ValueError("Certificate expired")
            con.execute(
                "UPDATE clearance_certificates SET status=?, consumed_at=? WHERE certificate_id=?",
                (STATUS_CONSUMED, _utc_iso(), str(certificate_id)),
            )
            con.commit()
        return self.get_by_certificate_id(certificate_id) or {}

    def revoke(self, certificate_id: str, *, note: str = "") -> dict[str, Any]:
        with closing(self._conn()) as con:
            row = con.execute(
                "SELECT * FROM clearance_certificates WHERE certificate_id=?",
                (str(certificate_id),),
            ).fetchone()
            if row is None:
                raise ValueError("Certificate not found")
            if row["status"] in (STATUS_CONSUMED, STATUS_REVOKED):
                raise ValueError(f"Cannot revoke status={row['status']}")
            con.execute(
                "UPDATE clearance_certificates SET status=?, revoked_at=?, revoke_note=? WHERE certificate_id=?",
                (STATUS_REVOKED, _utc_iso(), (note or "")[:500], str(certificate_id)),
            )
            con.commit()
        return self.get_by_certificate_id(certificate_id) or {}

    def summary(
        self,
        *,
        store_ids: list[str] | None = None,
        alert_date: str | None = None,
    ) -> dict[str, Any]:
        self.expire_stale()
        rows = self.list_recent(store_ids=store_ids, limit=5000)
        if alert_date:
            day = str(alert_date)[:10]
            rows = [r for r in rows if str(r.get("alert_date") or "")[:10] == day]
        by = {s: 0 for s in CERT_STATUSES}
        for r in rows:
            st = str(r.get("status") or "")
            if st in by:
                by[st] += 1
        return {
            "n_certificates": len(rows),
            "by_status": by,
            "n_replenishment_eligible_issued": sum(
                1 for r in rows if r.get("status") == STATUS_ISSUED and int(r.get("replenishment_eligible") or 0) == 1
            ),
            "alert_date": str(alert_date)[:10] if alert_date else None,
        }

    def assert_issuable_for_approve(self, certificate_id: str) -> dict[str, Any]:
        """Raise if certificate cannot authorize an adjustment approval."""
        self.expire_stale()
        cert = self.get_by_certificate_id(str(certificate_id))
        if cert is None:
            raise ValueError("Clearance certificate not found — cannot approve adjustment")
        if cert["status"] != STATUS_ISSUED:
            raise ValueError(
                f"Clearance certificate not issuable (status={cert['status']}) — cannot approve"
            )
        if str(cert["valid_until"]) < _utc_iso():
            self.expire_stale()
            raise ValueError("Clearance certificate expired — cannot approve adjustment")
        return cert
