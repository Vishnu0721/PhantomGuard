"""WP2.2 — Stock adjustment / replenishment *proposals* (human-approved).

Creates pending proposals from confirmed empty/damage counts. Approval is
append-only; ERP mutation goes through integrations.erp_stub only.

When VRU is enabled, proposals carry a clearance `certificate_id`. Approve
consumes the certificate and logs a replenishment-unlock stub packet.
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from src.audit_service import CONFIRMED
from src.integrations.erp_stub import would_post_adjustment, would_post_replenishment_unlock

STATUS_PENDING = "pending"
STATUS_APPROVED = "approved"
STATUS_REJECTED = "rejected"
PROPOSAL_STATUSES = (STATUS_PENDING, STATUS_APPROVED, STATUS_REJECTED)

PROPOSAL_SCHEMA = """
CREATE TABLE IF NOT EXISTS adjustment_proposals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id INTEGER,
    audit_id INTEGER,
    alert_date TEXT NOT NULL,
    store_id TEXT NOT NULL,
    sku_id TEXT NOT NULL,
    system_on_hand REAL,
    proposed_on_hand REAL NOT NULL,
    reason TEXT NOT NULL,
    status TEXT NOT NULL,
    requested_by_user_id TEXT NOT NULL,
    requested_by_name TEXT,
    approved_by_user_id TEXT,
    approved_by_role TEXT,
    created_at TEXT NOT NULL,
    decided_at TEXT,
    decision_note TEXT,
    certificate_id TEXT
);
CREATE INDEX IF NOT EXISTS ix_adj_pending ON adjustment_proposals(status, store_id);
CREATE INDEX IF NOT EXISTS ix_adj_sku ON adjustment_proposals(alert_date, store_id, sku_id);
"""


class AdjustmentSelfApprovalError(PermissionError):
    pass


def _utc_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


def should_propose_adjustment(*, outcome: str, has_count: bool) -> bool:
    return outcome in CONFIRMED and bool(has_count)


class AdjustmentProposalStore:
    def __init__(self, db_path: str | Path, *, erp_sink: str | Path | None = None):
        self.db_path = Path(db_path)
        self.erp_sink = Path(erp_sink) if erp_sink else self.db_path.with_name("erp_stub_log.jsonl")
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._conn()) as con:
            con.executescript(PROPOSAL_SCHEMA)
            cols = {r[1] for r in con.execute("PRAGMA table_info(adjustment_proposals)").fetchall()}
            if "certificate_id" not in cols:
                con.execute("ALTER TABLE adjustment_proposals ADD COLUMN certificate_id TEXT")
            con.commit()

    def _conn(self) -> sqlite3.Connection:
        con = sqlite3.connect(self.db_path, timeout=30)
        con.row_factory = sqlite3.Row
        try:
            con.execute("PRAGMA journal_mode=WAL")
        except sqlite3.Error:
            pass
        return con

    def create(
        self,
        *,
        case_id: int | None,
        audit_id: int | None,
        alert_date: str,
        store_id: str,
        sku_id: str,
        system_on_hand: float | None,
        proposed_on_hand: float,
        reason: str,
        requested_by_user_id: str,
        requested_by_name: str = "",
        certificate_id: str | None = None,
    ) -> int:
        reason = (reason or "").strip() or "Confirmed shortage — propose system stock correction"
        with closing(self._conn()) as con:
            cur = con.execute(
                "INSERT INTO adjustment_proposals "
                "(case_id, audit_id, alert_date, store_id, sku_id, system_on_hand, proposed_on_hand, "
                "reason, status, requested_by_user_id, requested_by_name, created_at, certificate_id) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    case_id,
                    audit_id,
                    str(alert_date)[:10],
                    str(store_id),
                    str(sku_id),
                    system_on_hand,
                    float(proposed_on_hand),
                    reason[:500],
                    STATUS_PENDING,
                    str(requested_by_user_id),
                    (requested_by_name or "")[:120],
                    _utc_iso(),
                    certificate_id,
                ),
            )
            con.commit()
            return int(cur.lastrowid)

    def list_pending(self, *, store_ids: list[str] | None = None, limit: int = 100) -> list[dict[str, Any]]:
        with closing(self._conn()) as con:
            if store_ids is not None:
                if not store_ids:
                    return []
                ph = ",".join("?" * len(store_ids))
                rows = con.execute(
                    f"SELECT * FROM adjustment_proposals WHERE status=? AND store_id IN ({ph}) "
                    "ORDER BY id DESC LIMIT ?",
                    (STATUS_PENDING, *[str(s) for s in store_ids], int(limit)),
                ).fetchall()
            else:
                rows = con.execute(
                    "SELECT * FROM adjustment_proposals WHERE status=? ORDER BY id DESC LIMIT ?",
                    (STATUS_PENDING, int(limit)),
                ).fetchall()
            return [dict(r) for r in rows]

    def get(self, proposal_id: int) -> dict[str, Any] | None:
        with closing(self._conn()) as con:
            row = con.execute(
                "SELECT * FROM adjustment_proposals WHERE id=?",
                (int(proposal_id),),
            ).fetchone()
            return dict(row) if row else None

    def decide(
        self,
        proposal_id: int,
        *,
        approve: bool,
        actor_user_id: str,
        actor_role: str,
        note: str = "",
    ) -> dict[str, Any]:
        with closing(self._conn()) as con:
            row = con.execute(
                "SELECT * FROM adjustment_proposals WHERE id=?",
                (int(proposal_id),),
            ).fetchone()
            if row is None:
                raise ValueError("Proposal not found")
            if row["status"] != STATUS_PENDING:
                raise ValueError(f"Proposal already {row['status']}")
            # Requester cannot approve their own proposal (maker-checker).
            if approve and str(actor_user_id) == str(row["requested_by_user_id"]):
                raise AdjustmentSelfApprovalError("You cannot approve your own adjustment proposal.")

            cert_id = row["certificate_id"] if "certificate_id" in row.keys() else None
            # VRU: validate certificate *before* approving so we never mark approved
            # then fail unlock (would leave an unlocked ERP stub without a live cert).
            if approve and cert_id:
                from src.vru import ClearanceCertificateStore

                ClearanceCertificateStore(self.db_path).assert_issuable_for_approve(str(cert_id))

            status = STATUS_APPROVED if approve else STATUS_REJECTED
            con.execute(
                "UPDATE adjustment_proposals SET status=?, approved_by_user_id=?, approved_by_role=?, "
                "decided_at=?, decision_note=? WHERE id=?",
                (
                    status,
                    str(actor_user_id),
                    str(actor_role),
                    _utc_iso(),
                    (note or "")[:500],
                    int(proposal_id),
                ),
            )
            con.commit()
            payload = dict(row)
            payload["status"] = status

        erp_result = None
        unlock_result = None
        if approve:
            cert_id = payload.get("certificate_id")
            if cert_id:
                from src.vru import ClearanceCertificateStore

                vru = ClearanceCertificateStore(self.db_path)
                try:
                    consumed = vru.consume(str(cert_id))
                except Exception:
                    # Roll proposal back to pending if consume races after validate.
                    with closing(self._conn()) as con:
                        con.execute(
                            "UPDATE adjustment_proposals SET status=?, approved_by_user_id=NULL, "
                            "approved_by_role=NULL, decided_at=NULL, decision_note=? WHERE id=?",
                            (STATUS_PENDING, "Rollback — certificate consume failed", int(proposal_id)),
                        )
                        con.commit()
                    raise
                packet = None
                raw_pkt = consumed.get("unlock_packet_json")
                if raw_pkt:
                    try:
                        packet = json.loads(raw_pkt) if isinstance(raw_pkt, str) else raw_pkt
                    except (TypeError, json.JSONDecodeError):
                        packet = None
                unlock_result = would_post_replenishment_unlock(
                    certificate_id=str(cert_id),
                    store_id=str(payload["store_id"]),
                    sku_id=str(payload["sku_id"]),
                    proposed_on_hand=float(payload["proposed_on_hand"]),
                    cause_code=consumed.get("cause_code"),
                    evidence_hash=consumed.get("evidence_hash"),
                    valid_until=consumed.get("valid_until"),
                    policy_version=consumed.get("policy_version"),
                    approved_by=str(actor_user_id),
                    sink_path=self.erp_sink,
                    unlock_packet=packet,
                )
            erp_result = would_post_adjustment(
                proposal_id=int(proposal_id),
                store_id=str(payload["store_id"]),
                sku_id=str(payload["sku_id"]),
                proposed_on_hand=float(payload["proposed_on_hand"]),
                reason=str(payload.get("reason") or ""),
                approved_by=str(actor_user_id),
                sink_path=self.erp_sink,
                certificate_id=str(cert_id) if cert_id else None,
                replenishment_eligible=True if cert_id else None,
            )
        return {
            "proposal": self.get(proposal_id),
            "erp_stub": erp_result,
            "unlock_stub": unlock_result,
        }
