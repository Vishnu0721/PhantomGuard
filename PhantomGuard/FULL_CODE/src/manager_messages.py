"""Wave D — human-in-the-loop peer stock-check messages.

Store manager drafts a message → email "review & send" to their own inbox →
they edit / confirm → peer receives the final mail. Never moves stock.
Does not change ranking / P@20.
"""

from __future__ import annotations

import logging
import secrets
import sqlite3
import uuid
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

log = logging.getLogger("phantomguard.manager_messages")

STATUS_DRAFT = "draft"
STATUS_PENDING_REVIEW = "pending_review"
STATUS_SENT = "sent"
STATUS_CANCELLED = "cancelled"
STATUSES = (STATUS_DRAFT, STATUS_PENDING_REVIEW, STATUS_SENT, STATUS_CANCELLED)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS manager_messages (
    id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    author_user_id TEXT NOT NULL,
    author_email TEXT NOT NULL,
    author_role TEXT,
    status TEXT NOT NULL,
    sku_id TEXT,
    product_name TEXT,
    from_store_id TEXT,
    to_store_id TEXT,
    alert_date TEXT,
    subject TEXT NOT NULL,
    body_text TEXT NOT NULL,
    review_token TEXT,
    peer_email TEXT,
    sent_channel TEXT,
    note TEXT
);
CREATE INDEX IF NOT EXISTS idx_mgr_msg_author ON manager_messages(author_user_id, status);
CREATE INDEX IF NOT EXISTS idx_mgr_msg_token ON manager_messages(review_token);
"""


def _utc_now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


def _cfg_messages(cfg: dict | None) -> dict:
    return dict(((cfg or {}).get("innovations") or {}).get("manager_messages") or {})


def messages_enabled(cfg: dict | None) -> bool:
    return bool(_cfg_messages(cfg).get("enabled", False))


class ManagerMessageStore:
    def __init__(self, db_path: Path | str) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._conn()) as con:
            con.executescript(_SCHEMA)
            con.commit()

    def _conn(self) -> sqlite3.Connection:
        con = sqlite3.connect(str(self.db_path), timeout=30)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA journal_mode=WAL")
        return con

    def create_draft(
        self,
        *,
        author_user_id: str,
        author_email: str,
        author_role: str | None,
        subject: str,
        body_text: str,
        sku_id: str | None = None,
        product_name: str | None = None,
        from_store_id: str | None = None,
        to_store_id: str | None = None,
        alert_date: str | None = None,
    ) -> dict[str, Any]:
        mid = str(uuid.uuid4())
        now = _utc_now()
        with closing(self._conn()) as con:
            con.execute(
                "INSERT INTO manager_messages "
                "(id, created_at, updated_at, author_user_id, author_email, author_role, status, "
                "sku_id, product_name, from_store_id, to_store_id, alert_date, subject, body_text) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    mid,
                    now,
                    now,
                    author_user_id,
                    (author_email or "").strip().lower(),
                    author_role,
                    STATUS_DRAFT,
                    sku_id,
                    product_name,
                    from_store_id,
                    to_store_id,
                    alert_date,
                    subject.strip(),
                    body_text,
                ),
            )
            con.commit()
        return self.get(mid) or {"id": mid}

    def get(self, message_id: str) -> dict[str, Any] | None:
        with closing(self._conn()) as con:
            row = con.execute(
                "SELECT * FROM manager_messages WHERE id = ?",
                (message_id,),
            ).fetchone()
        return dict(row) if row else None

    def get_by_token(self, token: str) -> dict[str, Any] | None:
        with closing(self._conn()) as con:
            row = con.execute(
                "SELECT * FROM manager_messages WHERE review_token = ?",
                (token,),
            ).fetchone()
        return dict(row) if row else None

    def list_for_author(self, author_user_id: str, *, limit: int = 20) -> list[dict[str, Any]]:
        with closing(self._conn()) as con:
            rows = con.execute(
                "SELECT * FROM manager_messages WHERE author_user_id = ? ORDER BY updated_at DESC LIMIT ?",
                (author_user_id, int(limit)),
            ).fetchall()
        return [dict(r) for r in rows]

    def update_body(self, message_id: str, *, subject: str, body_text: str) -> dict[str, Any] | None:
        with closing(self._conn()) as con:
            con.execute(
                "UPDATE manager_messages SET subject=?, body_text=?, updated_at=? WHERE id=?",
                (subject.strip(), body_text, _utc_now(), message_id),
            )
            con.commit()
        return self.get(message_id)

    def mark_pending_review(self, message_id: str) -> dict[str, Any] | None:
        token = secrets.token_urlsafe(24)
        with closing(self._conn()) as con:
            con.execute(
                "UPDATE manager_messages SET status=?, review_token=?, updated_at=? WHERE id=?",
                (STATUS_PENDING_REVIEW, token, _utc_now(), message_id),
            )
            con.commit()
        return self.get(message_id)

    def mark_sent(self, message_id: str, *, peer_email: str, channel: str) -> dict[str, Any] | None:
        with closing(self._conn()) as con:
            con.execute(
                "UPDATE manager_messages SET status=?, peer_email=?, sent_channel=?, "
                "review_token=NULL, updated_at=? WHERE id=?",
                (STATUS_SENT, peer_email.strip().lower(), channel, _utc_now(), message_id),
            )
            con.commit()
        return self.get(message_id)

    def cancel(self, message_id: str, *, note: str = "") -> dict[str, Any] | None:
        with closing(self._conn()) as con:
            con.execute(
                "UPDATE manager_messages SET status=?, note=?, review_token=NULL, updated_at=? WHERE id=?",
                (STATUS_CANCELLED, note[:500], _utc_now(), message_id),
            )
            con.commit()
        return self.get(message_id)


def split_subject_body(draft: str) -> tuple[str, str]:
    """Parse 'Subject: …\\n\\nbody' drafts into subject + body."""
    text = (draft or "").strip()
    if text.lower().startswith("subject:"):
        first, _, rest = text.partition("\n")
        subject = first.split(":", 1)[1].strip() or "Stock check request"
        body = rest.lstrip("\n")
        return subject, body
    return "Stock check request", text


def send_review_to_author(
    store: ManagerMessageStore,
    message_id: str,
    *,
    cfg: dict | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Email the author a review copy (human-in-loop). Opt-in via innovations.manager_messages."""
    from .ops_notify import send_plain_email

    msg = store.get(message_id)
    if not msg:
        return {"ok": False, "error": "message_not_found"}
    if not messages_enabled(cfg) and not dry_run:
        return {"ok": False, "error": "manager_messages_disabled"}
    pending = store.mark_pending_review(message_id)
    if not pending:
        return {"ok": False, "error": "update_failed"}
    token = pending["review_token"]
    to_email = pending["author_email"]
    subject = f"[Review] {pending['subject']}"
    body = (
        f"You drafted a peer stock-check message in PhantomGuard.\n\n"
        f"Review token: {token}\n"
        f"(Open SKU Investigation → Manager message outbox, paste the token, edit, then Send to peer.)\n\n"
        f"--- Draft ---\n"
        f"Subject: {pending['subject']}\n\n"
        f"{pending['body_text']}\n"
        f"---\n"
        f"PhantomGuard never transfers stock. Cancel if this was a mistake.\n"
    )
    if dry_run:
        return {"ok": True, "dry_run": True, "to": to_email, "token": token, "subject": subject}
    channel = send_plain_email(to_email=to_email, subject=subject, body_text=body)
    log.info("manager_message review mailed via %s to %s id=%s", channel, to_email, message_id)
    return {"ok": True, "channel": channel, "to": to_email, "token": token}


def confirm_send_to_peer(
    store: ManagerMessageStore,
    message_id: str,
    *,
    peer_email: str,
    subject: str | None = None,
    body_text: str | None = None,
    cfg: dict | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """After human edit, send the final message to the peer manager."""
    from .ops_notify import send_plain_email

    msg = store.get(message_id)
    if not msg:
        return {"ok": False, "error": "message_not_found"}
    if msg["status"] not in (STATUS_PENDING_REVIEW, STATUS_DRAFT):
        return {"ok": False, "error": f"bad_status:{msg['status']}"}
    if not messages_enabled(cfg) and not dry_run:
        return {"ok": False, "error": "manager_messages_disabled"}
    peer = (peer_email or "").strip().lower()
    if not peer or "@" not in peer:
        return {"ok": False, "error": "invalid_peer_email"}
    subj = (subject if subject is not None else msg["subject"]).strip()
    body = body_text if body_text is not None else msg["body_text"]
    store.update_body(message_id, subject=subj, body_text=body)
    if dry_run:
        return {"ok": True, "dry_run": True, "to": peer, "subject": subj}
    channel = send_plain_email(to_email=peer, subject=subj, body_text=body)
    store.mark_sent(message_id, peer_email=peer, channel=channel)
    log.info("manager_message sent via %s to peer %s id=%s", channel, peer, message_id)
    return {"ok": True, "channel": channel, "to": peer}
