"""PhantomGuard identity & RBAC (Phase 0).

Separate SQLite auth database — never touches inspection `audits` rows.
Passwords: Argon2id. Roles come only from server-side records after login.
OIDC-ready surface: authenticate_* returns the same user dict shape.
"""

from __future__ import annotations

import json
import secrets
import sqlite3
import uuid
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError

# --- Roles (trusted server-side codes) ---
ADMIN = "administrator"
STORE_MANAGER = "store_manager"
# Legacy code kept for DB rows / audit history only — not creatable or selectable.
LP_MANAGER = "lp_manager"
ROLES = (ADMIN, STORE_MANAGER)
ROLE_LABELS = {
    ADMIN: "Administrator",
    STORE_MANAGER: "Store Manager",
    LP_MANAGER: "Loss Prevention Manager (retired)",
}

# Page / action permission codes
PERM_VIEW_OVERVIEW = "view_overview"
PERM_VIEW_QUEUE = "view_queue"
PERM_VIEW_SKU = "view_sku"
PERM_RECORD_INSPECTION = "record_inspection"
PERM_VIEW_INSPECTION = "view_inspection"
PERM_VIEW_SALES_OPPS = "view_sales_opps"
PERM_VIEW_MODEL_EVAL = "view_model_eval"
PERM_VIEW_SAVINGS = "view_savings"
PERM_MANAGE_USERS = "manage_users"
PERM_EXPORT_AUDITS = "export_audits"
PERM_MANAGE_CASES = "manage_cases"
PERM_ASSIGN_CASES = "assign_cases"
PERM_VIEW_ALL_STORES = "view_all_stores"
PERM_APPROVE_DUAL_COUNT = "approve_dual_count"  # WP2.1 override
PERM_APPROVE_ADJUSTMENT = "approve_adjustment"  # WP2.2
PERM_ACK_ESCALATION = "ack_escalation"  # WP2.3
PERM_VIEW_CSPI = "view_cspi"  # Phase 1 chain investigations
PERM_SEND_OPS_MESSAGE = "send_ops_message"  # Wave D — human-in-loop peer mail

ROLE_PERMISSIONS: dict[str, frozenset[str]] = {
    ADMIN: frozenset(
        {
            PERM_VIEW_OVERVIEW,
            PERM_VIEW_QUEUE,
            PERM_VIEW_SKU,
            PERM_RECORD_INSPECTION,
            PERM_VIEW_INSPECTION,
            PERM_VIEW_SALES_OPPS,
            PERM_VIEW_MODEL_EVAL,
            PERM_VIEW_SAVINGS,
            PERM_MANAGE_USERS,
            PERM_EXPORT_AUDITS,
            PERM_MANAGE_CASES,
            PERM_ASSIGN_CASES,
            PERM_VIEW_ALL_STORES,
            PERM_APPROVE_DUAL_COUNT,
            PERM_APPROVE_ADJUSTMENT,
            PERM_ACK_ESCALATION,
            PERM_VIEW_CSPI,
            PERM_SEND_OPS_MESSAGE,
        }
    ),
    STORE_MANAGER: frozenset(
        {
            PERM_VIEW_OVERVIEW,
            PERM_VIEW_QUEUE,
            PERM_VIEW_SKU,
            PERM_RECORD_INSPECTION,
            PERM_VIEW_INSPECTION,
            PERM_VIEW_SALES_OPPS,
            PERM_VIEW_SAVINGS,
            PERM_MANAGE_CASES,
            PERM_ASSIGN_CASES,
            PERM_VIEW_CSPI,
            PERM_SEND_OPS_MESSAGE,
            # Dual-count for *others* via second inspection; admin approves overrides.
        }
    ),
}

PAGE_PERMISSION: dict[str, str] = {
    "executive_overview": PERM_VIEW_OVERVIEW,
    "priority_queue": PERM_VIEW_QUEUE,
    "sku_investigation": PERM_VIEW_SKU,
    "physical_inspection": PERM_VIEW_INSPECTION,
    "sales_opportunities": PERM_VIEW_SALES_OPPS,
    "model_evaluation": PERM_VIEW_MODEL_EVAL,
    "savings_calculator": PERM_VIEW_SAVINGS,
    "admin_users": PERM_MANAGE_USERS,
    "chain_investigations": PERM_VIEW_CSPI,
}

MIN_PASSWORD = 10
# Legacy floor-role minimum for admin-provisioned / script-reset Store Manager accounts.
# Self-register and forgot-password use MIN_PASSWORD_SELF_REGISTER (≥ 8). Prefer that for new users.
MIN_PASSWORD_FLOOR_PILOT = 4
FLOOR_PASSWORD_ROLES = frozenset({STORE_MANAGER})
DEFAULT_SESSION_HOURS = 8
DEFAULT_MAX_FAILURES = 5
DEFAULT_LOCKOUT_MINUTES = 15

# OTP challenge purposes (Phase 1 schema; register/reset APIs land in Phase 2).
OTP_PURPOSE_LOGIN = "login"
OTP_PURPOSE_REGISTER = "register"
OTP_PURPOSE_RESET = "reset"
OTP_PURPOSES = frozenset({OTP_PURPOSE_LOGIN, OTP_PURPOSE_REGISTER, OTP_PURPOSE_RESET})

_ph = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=2, hash_len=32, salt_len=16)

AUTH_SCHEMA = """
CREATE TABLE IF NOT EXISTS roles (
    code TEXT PRIMARY KEY,
    label TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    email TEXT NOT NULL UNIQUE COLLATE NOCASE,
    display_name TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    deactivated_at TEXT,
    created_by TEXT
);
CREATE TABLE IF NOT EXISTS user_roles (
    user_id TEXT NOT NULL REFERENCES users(id),
    role_code TEXT NOT NULL REFERENCES roles(code),
    PRIMARY KEY (user_id, role_code)
);
CREATE TABLE IF NOT EXISTS user_store_access (
    user_id TEXT NOT NULL REFERENCES users(id),
    store_id TEXT NOT NULL,
    PRIMARY KEY (user_id, store_id)
);
CREATE TABLE IF NOT EXISTS sessions (
    session_id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    revoked_at TEXT
);
CREATE TABLE IF NOT EXISTS login_attempts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    email TEXT NOT NULL COLLATE NOCASE,
    attempted_at TEXT NOT NULL,
    success INTEGER NOT NULL,
    ip_hint TEXT
);
CREATE TABLE IF NOT EXISTS auth_audit_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    actor_user_id TEXT,
    actor_role TEXT,
    action TEXT NOT NULL,
    target_user_id TEXT,
    store_id TEXT,
    detail TEXT
);
CREATE TABLE IF NOT EXISTS otp_challenges (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    email TEXT NOT NULL COLLATE NOCASE,
    role_intent TEXT NOT NULL,
    -- login | register | reset  (legacy rows migrated to 'login')
    purpose TEXT NOT NULL DEFAULT 'login',
    -- register: JSON with display_name, role, password_hash (never plaintext)
    payload_json TEXT,
    code_hash TEXT NOT NULL,
    salt TEXT NOT NULL,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    consumed_at TEXT,
    attempts INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS password_reset_tokens (
    token TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id),
    email TEXT NOT NULL COLLATE NOCASE,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    consumed_at TEXT
);
-- Pending self-register (UniSup-style): hashed password lives here until OTP verify.
-- Status email_pending → user row created only in verify_registration.
CREATE TABLE IF NOT EXISTS registration_requests (
    email TEXT PRIMARY KEY COLLATE NOCASE,
    status TEXT NOT NULL,
    role_code TEXT NOT NULL,
    display_name TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_login_email_time ON login_attempts(email, attempted_at);
CREATE INDEX IF NOT EXISTS ix_sessions_user ON sessions(user_id);
CREATE INDEX IF NOT EXISTS ix_auth_audit_time ON auth_audit_logs(created_at);
CREATE INDEX IF NOT EXISTS ix_otp_email_time ON otp_challenges(email, created_at);
"""
# Note: ix_otp_email_purpose_time is created in _migrate_otp_schema after purpose exists
# (CREATE INDEX in AUTH_SCHEMA would fail on legacy DBs that lack the column yet).

REG_STATUS_EMAIL_PENDING = "email_pending"
REG_STATUS_VERIFIED = "verified"

# Self-registration and self-reset require ≥ 8 characters (stronger than legacy floor minimum).
MIN_PASSWORD_SELF_REGISTER = 8
RESET_TOKEN_TTL_SECONDS = 15 * 60


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _iso(dt: datetime) -> str:
    return dt.astimezone(UTC).replace(microsecond=0).isoformat()


def hash_password(password: str) -> str:
    return _ph.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bool(_ph.verify(password_hash, password))
    except (VerifyMismatchError, ValueError, TypeError):
        return False


def role_permissions(role: str) -> frozenset[str]:
    return ROLE_PERMISSIONS.get(role, frozenset())


def has_permission(role: str, perm: str) -> bool:
    return perm in role_permissions(role)


class IdentityStore:
    """Server-side identity DB (separate file from inspection audits)."""

    def __init__(
        self,
        db_path: str | Path,
        *,
        session_hours: int = DEFAULT_SESSION_HOURS,
        max_failures: int = DEFAULT_MAX_FAILURES,
        lockout_minutes: int = DEFAULT_LOCKOUT_MINUTES,
    ):
        self.db_path = Path(db_path)
        self.session_hours = int(session_hours)
        self.max_failures = int(max_failures)
        self.lockout_minutes = int(lockout_minutes)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._conn()) as con:
            con.executescript(AUTH_SCHEMA)
            self._migrate_otp_schema(con)
            self._migrate_registration_requests(con)
            self._seed_roles(con)
            con.commit()

    def _conn(self) -> sqlite3.Connection:
        con = sqlite3.connect(self.db_path, timeout=30)
        con.row_factory = sqlite3.Row
        try:
            con.execute("PRAGMA foreign_keys=ON")
            con.execute("PRAGMA journal_mode=WAL")
        except sqlite3.Error:
            pass
        return con

    @staticmethod
    def _table_columns(con: sqlite3.Connection, table: str) -> set[str]:
        rows = con.execute(f"PRAGMA table_info({table})").fetchall()
        return {str(r["name"] if isinstance(r, sqlite3.Row) else r[1]) for r in rows}

    def _migrate_otp_schema(self, con: sqlite3.Connection) -> None:
        """Phase 1 — additive columns on existing auth.db otp_challenges (idempotent).

        New installs already get purpose/payload_json from AUTH_SCHEMA.
        Legacy DBs created before Phase 1 only had email/role/code columns.
        """
        cols = self._table_columns(con, "otp_challenges")
        if not cols:
            return
        if "purpose" not in cols:
            con.execute("ALTER TABLE otp_challenges ADD COLUMN purpose TEXT NOT NULL DEFAULT 'login'")
        if "payload_json" not in cols:
            con.execute("ALTER TABLE otp_challenges ADD COLUMN payload_json TEXT")
        # Index may already exist on fresh schema; IGNORE via try or IF NOT EXISTS.
        con.execute(
            "CREATE INDEX IF NOT EXISTS ix_otp_email_purpose_time ON otp_challenges(email, purpose, created_at)"
        )

    def _migrate_registration_requests(self, con: sqlite3.Connection) -> None:
        """Additive table for email_pending self-register (idempotent)."""
        con.execute(
            """
            CREATE TABLE IF NOT EXISTS registration_requests (
                email TEXT PRIMARY KEY COLLATE NOCASE,
                status TEXT NOT NULL,
                role_code TEXT NOT NULL,
                display_name TEXT NOT NULL,
                password_hash TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )

    def _invalidate_open_otps(
        self,
        con: sqlite3.Connection,
        email: str,
        *,
        purpose: str,
    ) -> None:
        con.execute(
            "UPDATE otp_challenges SET consumed_at = ? WHERE email = ? AND purpose = ? AND consumed_at IS NULL",
            (_iso(_utc_now()), email, purpose),
        )

    def _discard_latest_otp(
        self,
        con: sqlite3.Connection,
        email: str,
        *,
        purpose: str,
    ) -> None:
        """Remove the newest OTP row (used when email send fails — code never delivered).

        Deletes instead of consume-only so resend is not blocked by the 60s cooldown
        on a challenge that never reached the inbox. Pending registration_requests stay.
        """
        row = con.execute(
            "SELECT id FROM otp_challenges WHERE email = ? AND purpose = ? ORDER BY id DESC LIMIT 1",
            (email, purpose),
        ).fetchone()
        if row is not None:
            con.execute("DELETE FROM otp_challenges WHERE id = ?", (row["id"],))

    def _upsert_registration_request(
        self,
        con: sqlite3.Connection,
        *,
        email: str,
        role: str,
        display_name: str,
        password_hash: str,
    ) -> None:
        now = _iso(_utc_now())
        existing = con.execute(
            "SELECT email FROM registration_requests WHERE email = ?",
            (email,),
        ).fetchone()
        if existing:
            con.execute(
                "UPDATE registration_requests SET status = ?, role_code = ?, "
                "display_name = ?, password_hash = ?, updated_at = ? WHERE email = ?",
                (REG_STATUS_EMAIL_PENDING, role, display_name, password_hash, now, email),
            )
        else:
            con.execute(
                "INSERT INTO registration_requests "
                "(email, status, role_code, display_name, password_hash, created_at, updated_at) "
                "VALUES (?,?,?,?,?,?,?)",
                (email, REG_STATUS_EMAIL_PENDING, role, display_name, password_hash, now, now),
            )

    def otp_schema_info(self) -> dict[str, Any]:
        """Diagnostics for Phase 0/1 — which OTP columns are present."""
        with closing(self._conn()) as con:
            cols = sorted(self._table_columns(con, "otp_challenges"))
        return {
            "otp_columns": cols,
            "has_purpose": "purpose" in cols,
            "has_payload_json": "payload_json" in cols,
            "purposes_supported": sorted(OTP_PURPOSES),
        }

    def _seed_roles(self, con: sqlite3.Connection) -> None:
        for code, label in ROLE_LABELS.items():
            con.execute(
                "INSERT OR IGNORE INTO roles(code, label) VALUES (?, ?)",
                (code, label),
            )

    def _log(
        self,
        con: sqlite3.Connection,
        *,
        action: str,
        actor_user_id: str | None = None,
        actor_role: str | None = None,
        target_user_id: str | None = None,
        store_id: str | None = None,
        detail: str | None = None,
    ) -> None:
        con.execute(
            "INSERT INTO auth_audit_logs "
            "(created_at, actor_user_id, actor_role, action, target_user_id, store_id, detail) "
            "VALUES (?,?,?,?,?,?,?)",
            (_iso(_utc_now()), actor_user_id, actor_role, action, target_user_id, store_id, (detail or "")[:500]),
        )

    def count_users(self) -> int:
        with closing(self._conn()) as con:
            return int(con.execute("SELECT COUNT(*) FROM users").fetchone()[0])

    def count_admins(self) -> int:
        with closing(self._conn()) as con:
            return int(
                con.execute(
                    "SELECT COUNT(*) FROM users u "
                    "JOIN user_roles r ON u.id = r.user_id "
                    "WHERE r.role_code = ? AND u.is_active = 1",
                    (ADMIN,),
                ).fetchone()[0]
            )

    def create_user(
        self,
        *,
        email: str,
        password: str | None = None,
        display_name: str,
        role: str,
        store_ids: list[str] | None = None,
        actor_user_id: str | None = None,
        actor_role: str | None = None,
        password_hash: str | None = None,
    ) -> str:
        email = (email or "").strip().lower()
        display_name = (display_name or "").strip()
        if role not in ROLES:
            raise ValueError(f"Unknown role '{role}'")
        # Admin/bootstrap provision, or verified self-register after OTP.
        if actor_role is not None and actor_role not in (ADMIN, "bootstrap", "self_register"):
            raise PermissionError("Only an administrator can create accounts.")
        if not email or "@" not in email:
            raise ValueError("A valid email is required.")
        if password_hash:
            pwd_hash = password_hash
        else:
            if actor_role == "self_register":
                min_len = MIN_PASSWORD_SELF_REGISTER
            elif role in FLOOR_PASSWORD_ROLES:
                min_len = MIN_PASSWORD_FLOOR_PILOT
            else:
                min_len = MIN_PASSWORD
            if len(password or "") < min_len:
                raise ValueError(f"Password must be at least {min_len} characters for role '{role}'.")
            pwd_hash = hash_password(password or "")
        if not display_name:
            raise ValueError("Display name is required.")
        user_id = str(uuid.uuid4())
        with closing(self._conn()) as con:
            existing = con.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()
            if existing:
                raise ValueError("An account with that email already exists.")
            con.execute(
                "INSERT INTO users (id, email, display_name, password_hash, is_active, created_at, created_by) "
                "VALUES (?,?,?,?,1,?,?)",
                (user_id, email, display_name, pwd_hash, _iso(_utc_now()), actor_user_id),
            )
            con.execute(
                "INSERT INTO user_roles (user_id, role_code) VALUES (?, ?)",
                (user_id, role),
            )
            for sid in sorted({str(s) for s in (store_ids or []) if str(s).strip()}):
                con.execute(
                    "INSERT OR IGNORE INTO user_store_access (user_id, store_id) VALUES (?, ?)",
                    (user_id, sid),
                )
            self._log(
                con,
                action="user.create",
                actor_user_id=actor_user_id,
                actor_role=actor_role,
                target_user_id=user_id,
                detail=f"role={role}",
            )
            con.commit()
        return user_id

    def deactivate_user(self, user_id: str, *, actor_user_id: str, actor_role: str) -> None:
        if actor_role != ADMIN:
            raise PermissionError("Only an administrator can deactivate accounts.")
        with closing(self._conn()) as con:
            con.execute(
                "UPDATE users SET is_active = 0, deactivated_at = ? WHERE id = ?",
                (_iso(_utc_now()), user_id),
            )
            con.execute(
                "UPDATE sessions SET revoked_at = ? WHERE user_id = ? AND revoked_at IS NULL",
                (_iso(_utc_now()), user_id),
            )
            self._log(
                con,
                action="user.deactivate",
                actor_user_id=actor_user_id,
                actor_role=actor_role,
                target_user_id=user_id,
            )
            con.commit()

    def set_role(self, user_id: str, role: str, *, actor_user_id: str, actor_role: str) -> None:
        if role not in ROLES:
            raise ValueError(f"Unknown role '{role}'")
        if actor_role != ADMIN:
            raise PermissionError("Only an administrator can change roles.")
        if str(user_id) == str(actor_user_id) and role != ADMIN:
            raise PermissionError("Administrators cannot demote themselves via this path.")
        with closing(self._conn()) as con:
            con.execute("DELETE FROM user_roles WHERE user_id = ?", (user_id,))
            con.execute(
                "INSERT INTO user_roles (user_id, role_code) VALUES (?, ?)",
                (user_id, role),
            )
            self._log(
                con,
                action="user.set_role",
                actor_user_id=actor_user_id,
                actor_role=actor_role,
                target_user_id=user_id,
                detail=f"role={role}",
            )
            con.commit()

    def set_store_access(
        self,
        user_id: str,
        store_ids: list[str],
        *,
        actor_user_id: str,
        actor_role: str,
    ) -> None:
        if actor_role != ADMIN:
            raise PermissionError("Only an administrator can change store access.")
        stores = sorted({str(s) for s in store_ids if str(s).strip()})
        with closing(self._conn()) as con:
            con.execute("DELETE FROM user_store_access WHERE user_id = ?", (user_id,))
            for sid in stores:
                con.execute(
                    "INSERT INTO user_store_access (user_id, store_id) VALUES (?, ?)",
                    (user_id, sid),
                )
            self._log(
                con,
                action="user.set_stores",
                actor_user_id=actor_user_id,
                actor_role=actor_role,
                target_user_id=user_id,
                detail=f"n_stores={len(stores)}",
            )
            con.commit()

    def list_users(self) -> list[dict[str, Any]]:
        with closing(self._conn()) as con:
            rows = con.execute(
                "SELECT u.id, u.email, u.display_name, u.is_active, u.created_at, "
                "COALESCE(r.role_code, '') AS role "
                "FROM users u LEFT JOIN user_roles r ON r.user_id = u.id "
                "ORDER BY u.email"
            ).fetchall()
            out = []
            for r in rows:
                stores = [
                    x["store_id"]
                    for x in con.execute(
                        "SELECT store_id FROM user_store_access WHERE user_id = ? ORDER BY store_id",
                        (r["id"],),
                    ).fetchall()
                ]
                out.append(
                    {
                        "id": r["id"],
                        "email": r["email"],
                        "display_name": r["display_name"],
                        "is_active": bool(r["is_active"]),
                        "role": r["role"],
                        "store_ids": stores,
                        "created_at": r["created_at"],
                    }
                )
            return out

    def _user_payload(self, con: sqlite3.Connection, user_id: str) -> dict[str, Any] | None:
        row = con.execute(
            "SELECT u.id, u.email, u.display_name, u.is_active, "
            "COALESCE(r.role_code, '') AS role "
            "FROM users u LEFT JOIN user_roles r ON r.user_id = u.id "
            "WHERE u.id = ?",
            (user_id,),
        ).fetchone()
        if row is None:
            return None
        stores = [
            x["store_id"]
            for x in con.execute(
                "SELECT store_id FROM user_store_access WHERE user_id = ? ORDER BY store_id",
                (user_id,),
            ).fetchall()
        ]
        role = row["role"]
        return {
            "id": row["id"],
            "user_id": row["id"],
            "email": row["email"],
            "username": row["email"],  # compat alias
            "display_name": row["display_name"],
            "role": role,
            "is_active": bool(row["is_active"]),
            "store_ids": stores,
            "permissions": sorted(role_permissions(role)),
        }

    def _is_locked(self, con: sqlite3.Connection, email: str) -> bool:
        since = _iso(_utc_now() - timedelta(minutes=self.lockout_minutes))
        fails = con.execute(
            "SELECT COUNT(*) FROM login_attempts WHERE email = ? AND success = 0 AND attempted_at >= ?",
            (email, since),
        ).fetchone()[0]
        return int(fails) >= self.max_failures

    def set_password(
        self,
        user_id: str,
        password: str,
        *,
        actor_user_id: str | None = None,
        actor_role: str | None = None,
    ) -> None:
        """Admin/bootstrap reset, or self_reset after a verified forgot-password OTP."""
        if actor_role is not None and actor_role not in (ADMIN, "bootstrap", "self_reset"):
            raise PermissionError("Only an administrator can reset passwords.")
        with closing(self._conn()) as con:
            row = con.execute(
                "SELECT u.id, r.role_code FROM users u JOIN user_roles r ON u.id = r.user_id WHERE u.id = ?",
                (user_id,),
            ).fetchone()
            if row is None:
                raise ValueError("User not found")
            role = row["role_code"]
            if actor_role == "self_reset":
                min_len = MIN_PASSWORD_SELF_REGISTER
            elif role in FLOOR_PASSWORD_ROLES:
                min_len = MIN_PASSWORD_FLOOR_PILOT
            else:
                min_len = MIN_PASSWORD
            if len(password or "") < min_len:
                raise ValueError(f"Password must be at least {min_len} characters for role '{role}'.")
            con.execute(
                "UPDATE users SET password_hash = ? WHERE id = ?",
                (hash_password(password), user_id),
            )
            self._log(
                con,
                action="user.set_password",
                actor_user_id=actor_user_id,
                actor_role=actor_role,
                target_user_id=user_id,
            )
            con.commit()

    def _otp_rate_limit_error(self, con: sqlite3.Connection, email: str) -> dict[str, Any] | None:
        """Return an error dict if send should be blocked; else None."""
        from src.email_otp import (
            OTP_RESEND_COOLDOWN_SECONDS,
            OTP_SEND_MAX_PER_WINDOW,
            OTP_SEND_WINDOW_SECONDS,
        )

        if self._is_locked(con, email):
            self._log(con, action="otp.locked", detail=email[:80])
            return {
                "ok": False,
                "message": "Too many failed attempts. Try again after the lockout window.",
            }
        since = _iso(_utc_now() - timedelta(seconds=OTP_SEND_WINDOW_SECONDS))
        recent = con.execute(
            "SELECT COUNT(*) FROM otp_challenges WHERE email = ? AND created_at >= ?",
            (email, since),
        ).fetchone()[0]
        if int(recent) >= OTP_SEND_MAX_PER_WINDOW:
            self._log(con, action="otp.rate_limited", detail=email[:80])
            return {
                "ok": False,
                "message": "Too many codes requested. Wait a few minutes and try again.",
            }
        last = con.execute(
            "SELECT created_at FROM otp_challenges WHERE email = ? ORDER BY id DESC LIMIT 1",
            (email,),
        ).fetchone()
        if last:
            try:
                created = datetime.fromisoformat(last["created_at"])
                if created.tzinfo is None:
                    created = created.replace(tzinfo=UTC)
                if (_utc_now() - created).total_seconds() < OTP_RESEND_COOLDOWN_SECONDS:
                    return {
                        "ok": False,
                        "message": "Please wait a minute before requesting another code.",
                    }
            except ValueError:
                pass
            return None

    def _mail_settings_or_error(
        self, env: dict[str, str] | None
    ) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        from src.email_otp import smtp_settings_from_env

        settings = smtp_settings_from_env(env)
        if not settings.get("configured"):
            return None, {
                "ok": False,
                "message": (
                    "Email delivery is not configured. Add real SMTP (Gmail App Password) "
                    "or PHANTOMGUARD_RESEND_API_KEY to FULL_CODE/.env, then restart Streamlit."
                ),
            }
        return settings, None

    def attempt_password_login(
        self,
        email: str,
        password: str,
        *,
        role_intent: str | None = None,
        ip_hint: str | None = None,
    ) -> dict[str, Any]:
        """Password login with explicit status (for UI). Never returns password hashes.

        ok=True → includes user payload with session_id.
        ok=False → code in {empty, locked, bad_credentials, role_mismatch, retired_role, error}.
        """
        email = (email or "").strip().lower()
        password = password or ""
        role_intent = (role_intent or "").strip() or None
        if not email or not password:
            return {"ok": False, "code": "empty", "message": "Enter email and password."}
        if role_intent is not None and role_intent not in ROLES:
            return {
                "ok": False,
                "code": "role_mismatch",
                "message": "Choose Administrator or Store Manager.",
            }

        try:
            with closing(self._conn()) as con:
                if self._is_locked(con, email):
                    self._log(con, action="login.locked", detail=email[:80])
                    con.execute(
                        "INSERT INTO login_attempts (email, attempted_at, success, ip_hint) VALUES (?,?,0,?)",
                        (email, _iso(_utc_now()), (ip_hint or "")[:64]),
                    )
                    con.commit()
                    return {
                        "ok": False,
                        "code": "locked",
                        "message": "Too many failed attempts. Try again in a few minutes.",
                    }
                row = con.execute(
                    "SELECT id, password_hash, is_active FROM users WHERE email = ?",
                    (email,),
                ).fetchone()
                creds_ok = False
                user_id = None
                if row is not None and int(row["is_active"]) == 1:
                    user_id = row["id"]
                    creds_ok = verify_password(password, row["password_hash"])
                if not creds_ok or user_id is None:
                    con.execute(
                        "INSERT INTO login_attempts (email, attempted_at, success, ip_hint) VALUES (?,?,0,?)",
                        (email, _iso(_utc_now()), (ip_hint or "")[:64]),
                    )
                    self._log(con, action="login.failure", detail=email[:80])
                    con.commit()
                    return {
                        "ok": False,
                        "code": "bad_credentials",
                        "message": "Sign-in failed. Check email and password.",
                    }
                payload = self._user_payload(con, user_id)
                if not payload:
                    con.execute(
                        "INSERT INTO login_attempts (email, attempted_at, success, ip_hint) VALUES (?,?,0,?)",
                        (email, _iso(_utc_now()), (ip_hint or "")[:64]),
                    )
                    self._log(con, action="login.failure", detail=email[:80])
                    con.commit()
                    return {
                        "ok": False,
                        "code": "bad_credentials",
                        "message": "Sign-in failed. Check email and password.",
                    }
                if role_intent and payload.get("role") != role_intent:
                    con.execute(
                        "INSERT INTO login_attempts (email, attempted_at, success, ip_hint) VALUES (?,?,0,?)",
                        (email, _iso(_utc_now()), (ip_hint or "")[:64]),
                    )
                    self._log(
                        con,
                        action="login.role_mismatch",
                        actor_user_id=user_id,
                        detail=f"{email[:60]} intent={role_intent}",
                    )
                    con.commit()
                    actual = ROLE_LABELS.get(str(payload.get("role") or ""), "another role")
                    return {
                        "ok": False,
                        "code": "role_mismatch",
                        "message": (
                            f"This account is registered as {actual}. "
                            "Choose that role under “Sign in as”, then try again."
                        ),
                        "actual_role": payload.get("role"),
                    }
                if payload.get("role") not in ROLES:
                    con.execute(
                        "INSERT INTO login_attempts (email, attempted_at, success, ip_hint) VALUES (?,?,0,?)",
                        (email, _iso(_utc_now()), (ip_hint or "")[:64]),
                    )
                    self._log(
                        con,
                        action="login.retired_role",
                        actor_user_id=user_id,
                        detail=f"{email[:60]} role={payload.get('role')}",
                    )
                    con.commit()
                    return {
                        "ok": False,
                        "code": "retired_role",
                        "message": "This account’s role is retired. Ask an administrator to reassign it.",
                    }
                session_id = secrets.token_urlsafe(32)
                now = _utc_now()
                exp = now + timedelta(hours=self.session_hours)
                con.execute(
                    "INSERT INTO sessions (session_id, user_id, created_at, expires_at) VALUES (?,?,?,?)",
                    (session_id, user_id, _iso(now), _iso(exp)),
                )
                con.execute(
                    "INSERT INTO login_attempts (email, attempted_at, success, ip_hint) VALUES (?,?,1,?)",
                    (email, _iso(_utc_now()), (ip_hint or "")[:64]),
                )
                self._log(
                    con,
                    action="login.success",
                    actor_user_id=user_id,
                    actor_role=payload.get("role"),
                    detail=email[:80],
                )
                con.commit()
                payload["session_id"] = session_id
                payload["expires_at"] = _iso(exp)
                return {"ok": True, "user": payload}
        except Exception as exc:  # noqa: BLE001 — surface soft message; log detail
            return {
                "ok": False,
                "code": "error",
                "message": f"Sign-in unavailable ({type(exc).__name__}). Restart the app and try again.",
            }

    def authenticate(
        self,
        email: str,
        password: str,
        *,
        role_intent: str | None = None,
        ip_hint: str | None = None,
    ) -> dict[str, Any] | None:
        """Verify credentials. Returns None on any failure (generic). Creates session on success.

        When role_intent is set, the account's assigned role must match (same rule as OTP).
        """
        result = self.attempt_password_login(
            email, password, role_intent=role_intent, ip_hint=ip_hint
        )
        if result.get("ok"):
            return result.get("user")
        return None

    def validate_session(self, session_id: str | None) -> dict[str, Any] | None:
        if not session_id:
            return None
        with closing(self._conn()) as con:
            row = con.execute(
                "SELECT session_id, user_id, expires_at, revoked_at FROM sessions WHERE session_id = ?",
                (session_id,),
            ).fetchone()
            if row is None or row["revoked_at"]:
                return None
            try:
                exp = datetime.fromisoformat(row["expires_at"])
            except ValueError:
                return None
            if exp.tzinfo is None:
                exp = exp.replace(tzinfo=UTC)
            if exp <= _utc_now():
                return None
            payload = self._user_payload(con, row["user_id"])
            if not payload or not payload.get("is_active"):
                return None
            if payload.get("role") not in ROLES:
                return None
            payload["session_id"] = row["session_id"]
            payload["expires_at"] = row["expires_at"]
            return payload

    def logout(self, session_id: str | None, *, user_id: str | None = None, role: str | None = None) -> None:
        if not session_id:
            return
        with closing(self._conn()) as con:
            con.execute(
                "UPDATE sessions SET revoked_at = ? WHERE session_id = ? AND revoked_at IS NULL",
                (_iso(_utc_now()), session_id),
            )
            self._log(con, action="logout", actor_user_id=user_id, actor_role=role)
            con.commit()

    def _create_session(self, con: sqlite3.Connection, user_id: str) -> tuple[str, str]:
        session_id = secrets.token_urlsafe(32)
        now = _utc_now()
        exp = now + timedelta(hours=self.session_hours)
        con.execute(
            "INSERT INTO sessions (session_id, user_id, created_at, expires_at) VALUES (?,?,?,?)",
            (session_id, user_id, _iso(now), _iso(exp)),
        )
        return session_id, _iso(exp)

    def request_email_otp(
        self,
        email: str,
        *,
        role_intent: str,
        send_fn=None,
        env: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """Start OTP login for an administrator-provisioned account.

        Honest errors for this internal product (no public registration):
        unknown email / wrong role / SMTP misconfig must not pretend a code was sent.
        """
        from src.email_otp import (
            OTP_RESEND_COOLDOWN_SECONDS,
            OTP_SEND_MAX_PER_WINDOW,
            OTP_SEND_WINDOW_SECONDS,
            OTP_TTL_SECONDS,
            generate_otp,
            hash_otp,
            send_otp_email,
            smtp_settings_from_env,
        )

        email = (email or "").strip().lower()
        role_intent = (role_intent or "").strip()
        if not email or "@" not in email:
            return {"ok": False, "message": "Enter a valid work email address."}
        if role_intent not in ROLES:
            return {"ok": False, "message": "Select a valid role."}

        settings = smtp_settings_from_env(env)
        if not settings.get("configured"):
            return {
                "ok": False,
                "message": (
                    "Email delivery is not configured. Add real SMTP (Gmail App Password) "
                    "or PHANTOMGUARD_RESEND_API_KEY to FULL_CODE/.env, then restart Streamlit."
                ),
            }

        with closing(self._conn()) as con:
            if self._is_locked(con, email):
                self._log(con, action="otp.locked", detail=email[:80])
                con.commit()
                return {
                    "ok": False,
                    "message": "Too many failed attempts. Try again after the lockout window.",
                }

            since = _iso(_utc_now() - timedelta(seconds=OTP_SEND_WINDOW_SECONDS))
            recent = con.execute(
                "SELECT COUNT(*) FROM otp_challenges WHERE email = ? AND created_at >= ?",
                (email, since),
            ).fetchone()[0]
            if int(recent) >= OTP_SEND_MAX_PER_WINDOW:
                self._log(con, action="otp.rate_limited", detail=email[:80])
                con.commit()
                return {
                    "ok": False,
                    "message": "Too many codes requested. Wait a few minutes and try again.",
                }

            last = con.execute(
                "SELECT created_at FROM otp_challenges WHERE email = ? ORDER BY id DESC LIMIT 1",
                (email,),
            ).fetchone()
            if last:
                try:
                    created = datetime.fromisoformat(last["created_at"])
                    if created.tzinfo is None:
                        created = created.replace(tzinfo=UTC)
                    if (_utc_now() - created).total_seconds() < OTP_RESEND_COOLDOWN_SECONDS:
                        return {
                            "ok": False,
                            "message": "Please wait a minute before requesting another code.",
                        }
                except ValueError:
                    pass

            row = con.execute(
                "SELECT id, is_active FROM users WHERE email = ?",
                (email,),
            ).fetchone()
            if row is None or int(row["is_active"]) != 1:
                self._log(con, action="otp.request_unknown", detail=email[:80])
                con.commit()
                return {
                    "ok": False,
                    "message": (
                        "No active PhantomGuard account for that email. "
                        "An administrator must provision it first "
                        "(User Administration or scripts/provision_admin.py / create_user.py)."
                    ),
                }

            payload = self._user_payload(con, row["id"]) or {}
            actual_role = payload.get("role") or ""
            if actual_role != role_intent:
                self._log(
                    con,
                    action="otp.role_mismatch_request",
                    actor_user_id=row["id"],
                    detail=f"{email[:60]} want={role_intent} have={actual_role}",
                )
                con.commit()
                return {
                    "ok": False,
                    "message": (
                        f"That email is registered as {ROLE_LABELS.get(actual_role, actual_role)}, "
                        f"not {ROLE_LABELS.get(role_intent, role_intent)}. "
                        "Choose the matching role, or ask an admin to change the assignment."
                    ),
                }

            code = generate_otp()
            salt = secrets.token_hex(16)
            digest = hash_otp(code, salt=salt)
            now = _utc_now()
            exp = now + timedelta(seconds=OTP_TTL_SECONDS)
            con.execute(
                "INSERT INTO otp_challenges "
                "(email, role_intent, purpose, payload_json, code_hash, salt, created_at, expires_at) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (
                    email,
                    role_intent,
                    OTP_PURPOSE_LOGIN,
                    None,
                    digest,
                    salt,
                    _iso(now),
                    _iso(exp),
                ),
            )
            con.commit()

        sender = send_fn or send_otp_email
        try:
            # Recipient is always the account email — never the SMTP/Resend "from" address.
            channel = sender(
                to_email=email,
                code=code,
                role_label=ROLE_LABELS.get(role_intent, role_intent),
                settings=settings,
                purpose=OTP_PURPOSE_LOGIN,
            )
        except TypeError:
            # Older test doubles may not accept purpose=
            channel = sender(
                to_email=email,
                code=code,
                role_label=ROLE_LABELS.get(role_intent, role_intent),
                settings=settings,
            )
        except Exception as exc:
            with closing(self._conn()) as con:
                # Noteify/SMTP failed → discard undelivered OTP; account still exists for retry.
                self._discard_latest_otp(con, email, purpose=OTP_PURPOSE_LOGIN)
                self._log(con, action="otp.send_failed", detail=f"{email[:60]}:{str(exc)[:200]}")
                con.commit()
            return {"ok": False, "message": str(exc)}

        with closing(self._conn()) as con:
            self._log(
                con,
                action="otp.sent",
                detail=f"{email[:60]} via={channel or 'custom'}",
                actor_user_id=row["id"],
                actor_role=role_intent,
            )
            con.commit()
        return {
            "ok": True,
            "message": f"Verification code sent to {email}. Check inbox and spam (expires in 5 minutes).",
        }

    def verify_email_otp(
        self,
        email: str,
        code: str,
        *,
        role_intent: str,
        ip_hint: str | None = None,
    ) -> dict[str, Any] | None:
        """Verify login OTP + role intent against server role. Returns session payload or None."""
        from src.email_otp import OTP_MAX_ATTEMPTS, otp_matches

        email = (email or "").strip().lower()
        code = (code or "").strip()
        role_intent = (role_intent or "").strip()
        if not email or not code or role_intent not in ROLES:
            return None

        with closing(self._conn()) as con:
            if self._is_locked(con, email):
                self._log(con, action="login.locked", detail=email[:80])
                con.execute(
                    "INSERT INTO login_attempts (email, attempted_at, success, ip_hint) VALUES (?,?,0,?)",
                    (email, _iso(_utc_now()), (ip_hint or "")[:64]),
                )
                con.commit()
                return None

            challenge = con.execute(
                "SELECT * FROM otp_challenges WHERE email = ? AND consumed_at IS NULL "
                "AND COALESCE(purpose, 'login') = ? "
                "ORDER BY id DESC LIMIT 1",
                (email, OTP_PURPOSE_LOGIN),
            ).fetchone()
            ok = False
            user_id = None
            if challenge is not None:
                try:
                    exp = datetime.fromisoformat(challenge["expires_at"])
                except ValueError:
                    exp = _utc_now() - timedelta(seconds=1)
                if exp.tzinfo is None:
                    exp = exp.replace(tzinfo=UTC)
                attempts = int(challenge["attempts"] or 0)
                if exp > _utc_now() and attempts < OTP_MAX_ATTEMPTS:
                    match = otp_matches(code, salt=challenge["salt"], digest=challenge["code_hash"])
                    con.execute(
                        "UPDATE otp_challenges SET attempts = attempts + 1 WHERE id = ?",
                        (challenge["id"],),
                    )
                    if match:
                        # Role intent must match trusted server role (dropdown is UX, not authority).
                        payload_probe = None
                        row = con.execute(
                            "SELECT id, is_active FROM users WHERE email = ?",
                            (email,),
                        ).fetchone()
                        if row is not None and int(row["is_active"]) == 1:
                            payload_probe = self._user_payload(con, row["id"])
                        if (
                            payload_probe
                            and payload_probe.get("role") == role_intent
                            and challenge["role_intent"] == role_intent
                        ):
                            ok = True
                            user_id = row["id"]
                            con.execute(
                                "UPDATE otp_challenges SET consumed_at = ? WHERE id = ?",
                                (_iso(_utc_now()), challenge["id"]),
                            )
                        else:
                            self._log(
                                con,
                                action="otp.role_mismatch",
                                actor_user_id=(payload_probe or {}).get("id"),
                                detail=email[:80],
                            )

            con.execute(
                "INSERT INTO login_attempts (email, attempted_at, success, ip_hint) VALUES (?,?,?,?)",
                (email, _iso(_utc_now()), 1 if ok else 0, (ip_hint or "")[:64]),
            )
            if not ok or user_id is None:
                self._log(con, action="login.failure", detail=email[:80])
                con.commit()
                return None

            session_id, expires_at = self._create_session(con, user_id)
            payload = self._user_payload(con, user_id)
            self._log(
                con,
                action="login.success",
                actor_user_id=user_id,
                actor_role=(payload or {}).get("role"),
                detail=f"otp:{email[:80]}",
            )
            con.commit()
            if not payload:
                return None
            payload["session_id"] = session_id
            payload["expires_at"] = expires_at
            return payload

    def start_registration(
        self,
        *,
        email: str,
        password: str,
        display_name: str,
        role: str,
        send_fn=None,
        env: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """Begin self-register (UniSup order): pending request → OTP → Noteify → user only after verify.

        1) Reject if users already has that email
        2) Upsert registration_requests status=email_pending (hashed password here)
        3) Create register OTP challenge
        4) Send email (Noteify when configured)
        5) If send fails: invalidate OTP; leave pending request; no user row
        """
        from src.email_otp import OTP_TTL_SECONDS, generate_otp, hash_otp, send_otp_email

        email = (email or "").strip().lower()
        display_name = (display_name or "").strip()
        role = (role or "").strip()
        if not email or "@" not in email:
            return {"ok": False, "message": "Enter a valid work email address."}
        if role not in ROLES:
            return {"ok": False, "message": "Select a valid role."}
        if not display_name:
            return {"ok": False, "message": "Display name is required."}
        if len(password or "") < MIN_PASSWORD_SELF_REGISTER:
            return {
                "ok": False,
                "message": f"Password must be at least {MIN_PASSWORD_SELF_REGISTER} characters.",
            }
        if role == ADMIN and self.count_admins() > 0:
            return {
                "ok": False,
                "message": (
                    "An administrator already exists. Additional admins must be created "
                    "in User Administration (or ask an existing admin)."
                ),
            }

        settings, err = self._mail_settings_or_error(env)
        if err:
            return err

        pwd_hash = hash_password(password)
        with closing(self._conn()) as con:
            if con.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone():
                self._log(con, action="otp.register_duplicate", detail=email[:80])
                con.commit()
                return {"ok": False, "message": "An account with that email already exists. Sign in instead."}
            blocked = self._otp_rate_limit_error(con, email)
            if blocked:
                con.commit()
                return blocked

            self._upsert_registration_request(
                con,
                email=email,
                role=role,
                display_name=display_name,
                password_hash=pwd_hash,
            )
            self._invalidate_open_otps(con, email, purpose=OTP_PURPOSE_REGISTER)

            code = generate_otp()
            salt = secrets.token_hex(16)
            digest = hash_otp(code, salt=salt)
            now = _utc_now()
            exp = now + timedelta(seconds=OTP_TTL_SECONDS)
            # Mirror payload on the challenge for verify fallback; source of truth is registration_requests.
            payload = {
                "display_name": display_name,
                "role": role,
                "password_hash": pwd_hash,
            }
            con.execute(
                "INSERT INTO otp_challenges "
                "(email, role_intent, purpose, payload_json, code_hash, salt, created_at, expires_at) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (
                    email,
                    role,
                    OTP_PURPOSE_REGISTER,
                    json.dumps(payload),
                    digest,
                    salt,
                    _iso(now),
                    _iso(exp),
                ),
            )
            self._log(con, action="otp.register_pending", detail=f"{email[:60]} role={role}")
            con.commit()

        sender = send_fn or send_otp_email
        try:
            channel = self._call_otp_sender(
                sender,
                to_email=email,
                code=code,
                role_label=ROLE_LABELS.get(role, role),
                settings=settings,
                purpose=OTP_PURPOSE_REGISTER,
                display_name=display_name,
            )
        except Exception as exc:
            with closing(self._conn()) as con:
                # Invalidate undelivered code; leave registration_requests email_pending.
                self._discard_latest_otp(con, email, purpose=OTP_PURPOSE_REGISTER)
                self._log(con, action="otp.send_failed", detail=f"register:{email[:60]}:{str(exc)[:200]}")
                con.commit()
            return {
                "ok": False,
                "message": (
                    f"{exc} — verification email was not delivered. "
                    "Your registration is still pending; try again or tap Resend after fixing mail."
                ),
            }

        with closing(self._conn()) as con:
            self._log(con, action="otp.register_sent", detail=f"{email[:60]} via={channel or 'custom'}")
            con.commit()
        return {
            "ok": True,
            "message": f"Verification code sent to {email}. Check Inbox and Spam (expires in 5 minutes).",
            "channel": channel,
        }

    def resend_registration_otp(
        self,
        email: str,
        *,
        send_fn=None,
        env: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """Resend register OTP from email_pending registration_requests (no password re-entry)."""
        from src.email_otp import OTP_TTL_SECONDS, generate_otp, hash_otp, send_otp_email

        email = (email or "").strip().lower()
        if not email:
            return {"ok": False, "message": "Missing email."}
        settings, err = self._mail_settings_or_error(env)
        if err:
            return err
        with closing(self._conn()) as con:
            blocked = self._otp_rate_limit_error(con, email)
            if blocked:
                con.commit()
                return blocked
            pending = con.execute(
                "SELECT * FROM registration_requests WHERE email = ? AND status = ?",
                (email, REG_STATUS_EMAIL_PENDING),
            ).fetchone()
            if pending is None:
                # Fallback: open register challenge with payload (pre-migration flows).
                challenge = con.execute(
                    "SELECT * FROM otp_challenges WHERE email = ? AND consumed_at IS NULL "
                    "AND purpose = ? ORDER BY id DESC LIMIT 1",
                    (email, OTP_PURPOSE_REGISTER),
                ).fetchone()
                if challenge is None or not challenge["payload_json"]:
                    con.commit()
                    return {"ok": False, "message": "No pending registration. Go back and tap Continue."}
                try:
                    payload = json.loads(challenge["payload_json"] or "{}")
                except json.JSONDecodeError:
                    payload = {}
                role = str(payload.get("role") or challenge["role_intent"] or "")
                display_name = str(payload.get("display_name") or "").strip()
                password_hash = str(payload.get("password_hash") or "")
            else:
                role = pending["role_code"]
                display_name = pending["display_name"]
                password_hash = pending["password_hash"]
                payload = {
                    "display_name": display_name,
                    "role": role,
                    "password_hash": password_hash,
                }

            if role not in ROLES or not display_name or not password_hash:
                con.commit()
                return {"ok": False, "message": "No pending registration. Go back and tap Continue."}

            code = generate_otp()
            salt = secrets.token_hex(16)
            digest = hash_otp(code, salt=salt)
            now = _utc_now()
            exp = now + timedelta(seconds=OTP_TTL_SECONDS)
            self._invalidate_open_otps(con, email, purpose=OTP_PURPOSE_REGISTER)
            con.execute(
                "INSERT INTO otp_challenges "
                "(email, role_intent, purpose, payload_json, code_hash, salt, created_at, expires_at) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (
                    email,
                    role,
                    OTP_PURPOSE_REGISTER,
                    json.dumps(payload),
                    digest,
                    salt,
                    _iso(now),
                    _iso(exp),
                ),
            )
            self._log(con, action="otp.register_resent", detail=email[:80])
            con.commit()
        sender = send_fn or send_otp_email
        try:
            channel = self._call_otp_sender(
                sender,
                to_email=email,
                code=code,
                role_label=ROLE_LABELS.get(role, role),
                settings=settings,
                purpose=OTP_PURPOSE_REGISTER,
                display_name=display_name,
            )
        except Exception as exc:
            with closing(self._conn()) as con:
                self._discard_latest_otp(con, email, purpose=OTP_PURPOSE_REGISTER)
                self._log(con, action="otp.send_failed", detail=f"register_resend:{email[:60]}:{str(exc)[:200]}")
                con.commit()
            return {"ok": False, "message": str(exc)}
        return {
            "ok": True,
            "message": f"A new code was sent to {email}.",
            "channel": channel,
        }

    @staticmethod
    def _call_otp_sender(sender, *, to_email, code, role_label, settings, purpose, display_name=""):
        """Call send_fn with newest kwargs; degrade gracefully for older test doubles."""
        try:
            return sender(
                to_email=to_email,
                code=code,
                role_label=role_label,
                settings=settings,
                purpose=purpose,
                display_name=display_name,
            )
        except TypeError:
            try:
                return sender(
                    to_email=to_email,
                    code=code,
                    role_label=role_label,
                    settings=settings,
                    purpose=purpose,
                )
            except TypeError:
                return sender(
                    to_email=to_email,
                    code=code,
                    role_label=role_label,
                    settings=settings,
                )

    def verify_registration(self, email: str, code: str) -> dict[str, Any]:
        """Consume register OTP then create the user (provisionVerifiedRegistration)."""
        from src.email_otp import OTP_MAX_ATTEMPTS, otp_matches

        email = (email or "").strip().lower()
        code = (code or "").strip()
        if not email or not code:
            return {"ok": False, "message": "Enter the verification code from your email."}

        with closing(self._conn()) as con:
            challenge = con.execute(
                "SELECT * FROM otp_challenges WHERE email = ? AND consumed_at IS NULL "
                "AND purpose = ? ORDER BY id DESC LIMIT 1",
                (email, OTP_PURPOSE_REGISTER),
            ).fetchone()
            if challenge is None:
                return {"ok": False, "message": "No pending registration for that email. Start again."}
            try:
                exp = datetime.fromisoformat(challenge["expires_at"])
            except ValueError:
                exp = _utc_now() - timedelta(seconds=1)
            if exp.tzinfo is None:
                exp = exp.replace(tzinfo=UTC)
            attempts = int(challenge["attempts"] or 0)
            if exp <= _utc_now() or attempts >= OTP_MAX_ATTEMPTS:
                return {"ok": False, "message": "Code expired or too many attempts. Request a new one."}

            con.execute(
                "UPDATE otp_challenges SET attempts = attempts + 1 WHERE id = ?",
                (challenge["id"],),
            )
            if not otp_matches(code, salt=challenge["salt"], digest=challenge["code_hash"]):
                self._log(con, action="otp.register_bad_code", detail=email[:80])
                con.commit()
                return {"ok": False, "message": "Invalid code. Check the email and try again."}

            pending = con.execute(
                "SELECT * FROM registration_requests WHERE email = ? AND status = ?",
                (email, REG_STATUS_EMAIL_PENDING),
            ).fetchone()
            if pending is not None:
                role = pending["role_code"]
                display_name = (pending["display_name"] or "").strip()
                password_hash = pending["password_hash"] or ""
            else:
                try:
                    payload = json.loads(challenge["payload_json"] or "{}")
                except json.JSONDecodeError:
                    payload = {}
                role = str(payload.get("role") or challenge["role_intent"] or "")
                display_name = str(payload.get("display_name") or "").strip()
                password_hash = str(payload.get("password_hash") or "")

            if role not in ROLES or not display_name or not password_hash:
                con.commit()
                return {"ok": False, "message": "Registration data is incomplete. Start again."}
            if role == ADMIN and self.count_admins() > 0:
                con.commit()
                return {
                    "ok": False,
                    "message": "An administrator was created while you were verifying. Ask them to add you.",
                }

            con.execute(
                "UPDATE otp_challenges SET consumed_at = ? WHERE id = ?",
                (_iso(_utc_now()), challenge["id"]),
            )
            con.commit()

        try:
            user_id = self.create_user(
                email=email,
                display_name=display_name,
                role=role,
                store_ids=[],
                password_hash=password_hash,
                actor_role="self_register",
            )
        except Exception as exc:
            return {"ok": False, "message": str(exc)}

        with closing(self._conn()) as con:
            con.execute(
                "UPDATE registration_requests SET status = ?, updated_at = ? WHERE email = ?",
                (REG_STATUS_VERIFIED, _iso(_utc_now()), email),
            )
            self._log(
                con,
                action="otp.register_ok",
                actor_user_id=user_id,
                actor_role=role,
                target_user_id=user_id,
                detail=email[:80],
            )
            con.commit()
        return {
            "ok": True,
            "message": (
                f"Account created for {email}. Sign in with your password. "
                "Ask an administrator to assign store access if your queue is empty."
            ),
            "user_id": user_id,
            "role": role,
        }

    def start_password_reset(
        self,
        *,
        email: str,
        role_intent: str,
        send_fn=None,
        env: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """Phase 2 — forgot password: OTP to the account email (purpose=reset)."""
        from src.email_otp import OTP_TTL_SECONDS, generate_otp, hash_otp, send_otp_email

        email = (email or "").strip().lower()
        role_intent = (role_intent or "").strip()
        if not email or "@" not in email:
            return {"ok": False, "message": "Enter a valid work email address."}
        if role_intent not in ROLES:
            return {"ok": False, "message": "Select a valid role."}

        settings, err = self._mail_settings_or_error(env)
        if err:
            return err

        with closing(self._conn()) as con:
            blocked = self._otp_rate_limit_error(con, email)
            if blocked:
                con.commit()
                return blocked
            row = con.execute(
                "SELECT id, is_active FROM users WHERE email = ?",
                (email,),
            ).fetchone()
            if row is None or int(row["is_active"]) != 1:
                self._log(con, action="otp.reset_unknown", detail=email[:80])
                con.commit()
                return {"ok": False, "message": "No active account for that email."}
            payload = self._user_payload(con, row["id"]) or {}
            if payload.get("role") != role_intent:
                con.commit()
                return {
                    "ok": False,
                    "message": (
                        f"That email is registered as "
                        f"{ROLE_LABELS.get(payload.get('role') or '', payload.get('role'))}, "
                        f"not {ROLE_LABELS.get(role_intent, role_intent)}."
                    ),
                }
            code = generate_otp()
            salt = secrets.token_hex(16)
            digest = hash_otp(code, salt=salt)
            now = _utc_now()
            exp = now + timedelta(seconds=OTP_TTL_SECONDS)
            con.execute(
                "INSERT INTO otp_challenges "
                "(email, role_intent, purpose, payload_json, code_hash, salt, created_at, expires_at) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (email, role_intent, OTP_PURPOSE_RESET, None, digest, salt, _iso(now), _iso(exp)),
            )
            self._log(
                con,
                action="otp.reset_sent",
                actor_user_id=row["id"],
                actor_role=role_intent,
                detail=email[:60],
            )
            con.commit()

        sender = send_fn or send_otp_email
        try:
            try:
                channel = sender(
                    to_email=email,
                    code=code,
                    role_label=ROLE_LABELS.get(role_intent, role_intent),
                    settings=settings,
                    purpose=OTP_PURPOSE_RESET,
                )
            except TypeError:
                channel = sender(
                    to_email=email,
                    code=code,
                    role_label=ROLE_LABELS.get(role_intent, role_intent),
                    settings=settings,
                )
        except Exception as exc:
            with closing(self._conn()) as con:
                self._discard_latest_otp(con, email, purpose=OTP_PURPOSE_RESET)
                self._log(con, action="otp.send_failed", detail=f"reset:{email[:60]}:{str(exc)[:200]}")
                con.commit()
            return {"ok": False, "message": str(exc)}

        return {
            "ok": True,
            "message": f"Password-reset code sent to {email}. Check Inbox and Spam.",
            "channel": channel,
        }

    def verify_password_reset(self, email: str, code: str, *, role_intent: str) -> dict[str, Any]:
        """Verify reset OTP and issue a short-lived reset token (not a session)."""
        from src.email_otp import OTP_MAX_ATTEMPTS, otp_matches

        email = (email or "").strip().lower()
        code = (code or "").strip()
        role_intent = (role_intent or "").strip()
        if not email or not code or role_intent not in ROLES:
            return {"ok": False, "message": "Enter the code from your email."}

        with closing(self._conn()) as con:
            challenge = con.execute(
                "SELECT * FROM otp_challenges WHERE email = ? AND consumed_at IS NULL "
                "AND purpose = ? ORDER BY id DESC LIMIT 1",
                (email, OTP_PURPOSE_RESET),
            ).fetchone()
            if challenge is None:
                return {"ok": False, "message": "No pending password reset. Request a new code."}
            try:
                exp = datetime.fromisoformat(challenge["expires_at"])
            except ValueError:
                exp = _utc_now() - timedelta(seconds=1)
            if exp.tzinfo is None:
                exp = exp.replace(tzinfo=UTC)
            attempts = int(challenge["attempts"] or 0)
            con.execute(
                "UPDATE otp_challenges SET attempts = attempts + 1 WHERE id = ?",
                (challenge["id"],),
            )
            if exp <= _utc_now() or attempts >= OTP_MAX_ATTEMPTS:
                con.commit()
                return {"ok": False, "message": "Code expired or too many attempts. Request a new one."}
            if not otp_matches(code, salt=challenge["salt"], digest=challenge["code_hash"]):
                self._log(con, action="otp.reset_bad_code", detail=email[:80])
                con.commit()
                return {"ok": False, "message": "Invalid code."}
            if challenge["role_intent"] != role_intent:
                con.commit()
                return {"ok": False, "message": "Role does not match this reset request."}

            row = con.execute(
                "SELECT id, is_active FROM users WHERE email = ?",
                (email,),
            ).fetchone()
            if row is None or int(row["is_active"]) != 1:
                con.commit()
                return {"ok": False, "message": "Account not found."}
            payload = self._user_payload(con, row["id"]) or {}
            if payload.get("role") != role_intent:
                con.commit()
                return {"ok": False, "message": "Role mismatch."}

            con.execute(
                "UPDATE otp_challenges SET consumed_at = ? WHERE id = ?",
                (_iso(_utc_now()), challenge["id"]),
            )
            token = secrets.token_urlsafe(32)
            now = _utc_now()
            con.execute(
                "INSERT INTO password_reset_tokens (token, user_id, email, created_at, expires_at) VALUES (?,?,?,?,?)",
                (
                    token,
                    row["id"],
                    email,
                    _iso(now),
                    _iso(now + timedelta(seconds=RESET_TOKEN_TTL_SECONDS)),
                ),
            )
            self._log(
                con,
                action="otp.reset_ok",
                actor_user_id=row["id"],
                actor_role=role_intent,
                detail=email[:80],
            )
            con.commit()
        return {
            "ok": True,
            "reset_token": token,
            "message": "Code verified. Choose a new password.",
        }

    def complete_password_reset(
        self,
        *,
        email: str,
        reset_token: str,
        new_password: str,
    ) -> dict[str, Any]:
        """Apply new password using a token from verify_password_reset."""
        email = (email or "").strip().lower()
        reset_token = (reset_token or "").strip()
        if not email or not reset_token:
            return {"ok": False, "message": "Reset session expired. Start forgot-password again."}
        if len(new_password or "") < MIN_PASSWORD_SELF_REGISTER:
            return {
                "ok": False,
                "message": f"Password must be at least {MIN_PASSWORD_SELF_REGISTER} characters.",
            }

        with closing(self._conn()) as con:
            row = con.execute(
                "SELECT * FROM password_reset_tokens WHERE token = ? AND email = ? AND consumed_at IS NULL",
                (reset_token, email),
            ).fetchone()
            if row is None:
                return {"ok": False, "message": "Invalid or used reset link. Request a new code."}
            try:
                exp = datetime.fromisoformat(row["expires_at"])
            except ValueError:
                exp = _utc_now() - timedelta(seconds=1)
            if exp.tzinfo is None:
                exp = exp.replace(tzinfo=UTC)
            if exp <= _utc_now():
                return {"ok": False, "message": "Reset session expired. Request a new code."}
            user_id = row["user_id"]
            con.execute(
                "UPDATE password_reset_tokens SET consumed_at = ? WHERE token = ?",
                (_iso(_utc_now()), reset_token),
            )
            con.commit()

        try:
            self.set_password(
                user_id,
                new_password,
                actor_user_id=user_id,
                actor_role="self_reset",
            )
        except Exception as exc:
            return {"ok": False, "message": str(exc)}
        return {"ok": True, "message": "Password updated. Sign in with your new password."}

    def authorized_store_ids(self, user: dict[str, Any] | None) -> list[str] | None:
        """None = all stores (admin). Empty list = no stores. Else explicit list."""
        if not user:
            return []
        if has_permission(user.get("role", ""), PERM_VIEW_ALL_STORES):
            return None
        return list(user.get("store_ids") or [])

    def user_may_access_store(self, user: dict[str, Any] | None, store_id: str) -> bool:
        scope = self.authorized_store_ids(user)
        if scope is None:
            return True
        return str(store_id) in set(scope)


# --- Bootstrap helpers (admin provisioning; no public registration) ---


def bootstrap_admin_if_empty(
    store: IdentityStore,
    *,
    email: str,
    password: str,
    display_name: str = "Administrator",
) -> str | None:
    """Create the first admin when the auth DB has zero users. Returns user_id or None."""
    if store.count_users() > 0:
        return None
    return store.create_user(
        email=email,
        password=password,
        display_name=display_name,
        role=ADMIN,
        store_ids=[],
        actor_user_id=None,
        actor_role="bootstrap",
    )
