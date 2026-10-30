"""PhantomGuard identity & RBAC (Phase 0).

Separate SQLite auth database — never touches inspection `audits` rows.
Passwords: Argon2id. Roles come only from server-side records after login.
OIDC-ready surface: authenticate_* returns the same user dict shape.
"""
from __future__ import annotations

import secrets
import sqlite3
import time
import uuid
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError

# --- Roles (trusted server-side codes) ---
ADMIN = "administrator"
STORE_MANAGER = "store_manager"
LP_MANAGER = "lp_manager"
ROLES = (ADMIN, STORE_MANAGER, LP_MANAGER)
ROLE_LABELS = {
    ADMIN: "Administrator",
    STORE_MANAGER: "Store Manager",
    LP_MANAGER: "Loss Prevention Manager",
}

# Page / action permission codes
PERM_VIEW_OVERVIEW = "view_overview"
PERM_VIEW_QUEUE = "view_queue"
PERM_VIEW_SKU = "view_sku"
PERM_RECORD_INSPECTION = "record_inspection"
PERM_VIEW_INSPECTION = "view_inspection"
PERM_VIEW_SHRINK = "view_shrink"
PERM_VIEW_SALES_OPPS = "view_sales_opps"
PERM_VIEW_MODEL_EVAL = "view_model_eval"
PERM_VIEW_SAVINGS = "view_savings"
PERM_MANAGE_USERS = "manage_users"
PERM_REVIEW_LOSS = "review_loss"
PERM_EXPORT_AUDITS = "export_audits"
PERM_MANAGE_CASES = "manage_cases"
PERM_ASSIGN_CASES = "assign_cases"
PERM_VIEW_ALL_STORES = "view_all_stores"
PERM_APPROVE_DUAL_COUNT = "approve_dual_count"       # WP2.1 override
PERM_APPROVE_ADJUSTMENT = "approve_adjustment"       # WP2.2
PERM_ACK_ESCALATION = "ack_escalation"               # WP2.3

ROLE_PERMISSIONS: dict[str, frozenset[str]] = {
    ADMIN: frozenset({
        PERM_VIEW_OVERVIEW, PERM_VIEW_QUEUE, PERM_VIEW_SKU, PERM_RECORD_INSPECTION,
        PERM_VIEW_INSPECTION, PERM_VIEW_SHRINK, PERM_VIEW_SALES_OPPS, PERM_VIEW_MODEL_EVAL,
        PERM_VIEW_SAVINGS, PERM_MANAGE_USERS, PERM_REVIEW_LOSS, PERM_EXPORT_AUDITS,
        PERM_MANAGE_CASES, PERM_ASSIGN_CASES, PERM_VIEW_ALL_STORES,
        PERM_APPROVE_DUAL_COUNT, PERM_APPROVE_ADJUSTMENT, PERM_ACK_ESCALATION,
    }),
    STORE_MANAGER: frozenset({
        PERM_VIEW_OVERVIEW, PERM_VIEW_QUEUE, PERM_VIEW_SKU, PERM_RECORD_INSPECTION,
        PERM_VIEW_INSPECTION, PERM_VIEW_SHRINK, PERM_VIEW_SALES_OPPS, PERM_VIEW_SAVINGS,
        PERM_MANAGE_CASES, PERM_ASSIGN_CASES,
        # Store managers may dual-count for *others* via second inspection; no self-approve.
    }),
    LP_MANAGER: frozenset({
        PERM_VIEW_OVERVIEW, PERM_VIEW_QUEUE, PERM_VIEW_SKU, PERM_VIEW_INSPECTION,
        PERM_VIEW_SHRINK, PERM_VIEW_SALES_OPPS, PERM_VIEW_MODEL_EVAL, PERM_VIEW_SAVINGS,
        PERM_REVIEW_LOSS, PERM_EXPORT_AUDITS, PERM_MANAGE_CASES,
        PERM_APPROVE_DUAL_COUNT, PERM_APPROVE_ADJUSTMENT, PERM_ACK_ESCALATION,
    }),
}

PAGE_PERMISSION: dict[str, str] = {
    "executive_overview": PERM_VIEW_OVERVIEW,
    "priority_queue": PERM_VIEW_QUEUE,
    "sku_investigation": PERM_VIEW_SKU,
    "physical_inspection": PERM_VIEW_INSPECTION,
    "shrink_review": PERM_VIEW_SHRINK,
    "sales_opportunities": PERM_VIEW_SALES_OPPS,
    "model_evaluation": PERM_VIEW_MODEL_EVAL,
    "savings_calculator": PERM_VIEW_SAVINGS,
    "admin_users": PERM_MANAGE_USERS,
}

MIN_PASSWORD = 10
# Temporary floor-role pilot passwords (Store Manager / LP) until OTP is enabled for them.
# Administrators still require MIN_PASSWORD. Do not use short passwords in production.
MIN_PASSWORD_FLOOR_PILOT = 4
FLOOR_PASSWORD_ROLES = frozenset({STORE_MANAGER, LP_MANAGER})
DEFAULT_SESSION_HOURS = 8
DEFAULT_MAX_FAILURES = 5
DEFAULT_LOCKOUT_MINUTES = 15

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
    code_hash TEXT NOT NULL,
    salt TEXT NOT NULL,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    consumed_at TEXT,
    attempts INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS ix_login_email_time ON login_attempts(email, attempted_at);
CREATE INDEX IF NOT EXISTS ix_sessions_user ON sessions(user_id);
CREATE INDEX IF NOT EXISTS ix_auth_audit_time ON auth_audit_logs(created_at);
CREATE INDEX IF NOT EXISTS ix_otp_email_time ON otp_challenges(email, created_at);
"""


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat()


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

    def _seed_roles(self, con: sqlite3.Connection) -> None:
        for code, label in ROLE_LABELS.items():
            con.execute(
                "INSERT OR IGNORE INTO roles(code, label) VALUES (?, ?)", (code, label),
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
            (_iso(_utc_now()), actor_user_id, actor_role, action, target_user_id, store_id,
             (detail or "")[:500]),
        )

    def count_users(self) -> int:
        with closing(self._conn()) as con:
            return int(con.execute("SELECT COUNT(*) FROM users").fetchone()[0])

    def create_user(
        self,
        *,
        email: str,
        password: str,
        display_name: str,
        role: str,
        store_ids: list[str] | None = None,
        actor_user_id: str | None = None,
        actor_role: str | None = None,
    ) -> str:
        email = (email or "").strip().lower()
        display_name = (display_name or "").strip()
        if role not in ROLES:
            raise ValueError(f"Unknown role '{role}'")
        # Only administrators (or bootstrap) may create accounts — prevents role escalation.
        if actor_role is not None and actor_role not in (ADMIN, "bootstrap"):
            raise PermissionError("Only an administrator can create accounts.")
        if not email or "@" not in email:
            raise ValueError("A valid email is required.")
        min_len = MIN_PASSWORD_FLOOR_PILOT if role in FLOOR_PASSWORD_ROLES else MIN_PASSWORD
        if len(password or "") < min_len:
            raise ValueError(f"Password must be at least {min_len} characters for role '{role}'.")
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
                (user_id, email, display_name, hash_password(password), _iso(_utc_now()), actor_user_id),
            )
            con.execute(
                "INSERT INTO user_roles (user_id, role_code) VALUES (?, ?)", (user_id, role),
            )
            for sid in sorted({str(s) for s in (store_ids or []) if str(s).strip()}):
                con.execute(
                    "INSERT OR IGNORE INTO user_store_access (user_id, store_id) VALUES (?, ?)",
                    (user_id, sid),
                )
            self._log(
                con, action="user.create", actor_user_id=actor_user_id, actor_role=actor_role,
                target_user_id=user_id, detail=f"role={role}",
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
                con, action="user.deactivate", actor_user_id=actor_user_id, actor_role=actor_role,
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
                "INSERT INTO user_roles (user_id, role_code) VALUES (?, ?)", (user_id, role),
            )
            self._log(
                con, action="user.set_role", actor_user_id=actor_user_id, actor_role=actor_role,
                target_user_id=user_id, detail=f"role={role}",
            )
            con.commit()

    def set_store_access(
        self, user_id: str, store_ids: list[str], *, actor_user_id: str, actor_role: str,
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
                con, action="user.set_stores", actor_user_id=actor_user_id, actor_role=actor_role,
                target_user_id=user_id, detail=f"n_stores={len(stores)}",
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
                    x["store_id"] for x in con.execute(
                        "SELECT store_id FROM user_store_access WHERE user_id = ? ORDER BY store_id",
                        (r["id"],),
                    ).fetchall()
                ]
                out.append({
                    "id": r["id"], "email": r["email"], "display_name": r["display_name"],
                    "is_active": bool(r["is_active"]), "role": r["role"],
                    "store_ids": stores, "created_at": r["created_at"],
                })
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
            x["store_id"] for x in con.execute(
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
            "SELECT COUNT(*) FROM login_attempts "
            "WHERE email = ? AND success = 0 AND attempted_at >= ?",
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
        """Admin/bootstrap password reset. Floor roles may use short pilot passwords."""
        if actor_role is not None and actor_role not in (ADMIN, "bootstrap"):
            raise PermissionError("Only an administrator can reset passwords.")
        with closing(self._conn()) as con:
            row = con.execute(
                "SELECT u.id, r.role_code FROM users u "
                "JOIN user_roles r ON u.id = r.user_id WHERE u.id = ?",
                (user_id,),
            ).fetchone()
            if row is None:
                raise ValueError("User not found")
            role = row["role_code"]
            min_len = MIN_PASSWORD_FLOOR_PILOT if role in FLOOR_PASSWORD_ROLES else MIN_PASSWORD
            if len(password or "") < min_len:
                raise ValueError(f"Password must be at least {min_len} characters for role '{role}'.")
            con.execute(
                "UPDATE users SET password_hash = ? WHERE id = ?",
                (hash_password(password), user_id),
            )
            self._log(
                con, action="user.set_password", actor_user_id=actor_user_id, actor_role=actor_role,
                target_user_id=user_id,
            )
            con.commit()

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
        email = (email or "").strip().lower()
        role_intent = (role_intent or "").strip() or None
        with closing(self._conn()) as con:
            if self._is_locked(con, email):
                self._log(con, action="login.locked", detail=email[:80])
                con.execute(
                    "INSERT INTO login_attempts (email, attempted_at, success, ip_hint) VALUES (?,?,0,?)",
                    (email, _iso(_utc_now()), (ip_hint or "")[:64]),
                )
                con.commit()
                return None
            row = con.execute(
                "SELECT id, password_hash, is_active FROM users WHERE email = ?", (email,),
            ).fetchone()
            ok = False
            user_id = None
            if row is not None and int(row["is_active"]) == 1:
                user_id = row["id"]
                ok = verify_password(password or "", row["password_hash"])
            con.execute(
                "INSERT INTO login_attempts (email, attempted_at, success, ip_hint) VALUES (?,?,?,?)",
                (email, _iso(_utc_now()), 1 if ok else 0, (ip_hint or "")[:64]),
            )
            if not ok or user_id is None:
                self._log(con, action="login.failure", detail=email[:80])
                con.commit()
                return None
            payload = self._user_payload(con, user_id)
            if not payload:
                self._log(con, action="login.failure", detail=email[:80])
                con.commit()
                return None
            if role_intent and payload.get("role") != role_intent:
                self._log(
                    con, action="login.role_mismatch", actor_user_id=user_id,
                    detail=f"{email[:60]} intent={role_intent}",
                )
                con.commit()
                return None
            session_id = secrets.token_urlsafe(32)
            now = _utc_now()
            exp = now + timedelta(hours=self.session_hours)
            con.execute(
                "INSERT INTO sessions (session_id, user_id, created_at, expires_at) VALUES (?,?,?,?)",
                (session_id, user_id, _iso(now), _iso(exp)),
            )
            self._log(
                con, action="login.success", actor_user_id=user_id,
                actor_role=payload.get("role"), detail=email[:80],
            )
            con.commit()
            payload["session_id"] = session_id
            payload["expires_at"] = _iso(exp)
            return payload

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
                exp = exp.replace(tzinfo=timezone.utc)
            if exp <= _utc_now():
                return None
            payload = self._user_payload(con, row["user_id"])
            if not payload or not payload.get("is_active"):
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
                        created = created.replace(tzinfo=timezone.utc)
                    if (_utc_now() - created).total_seconds() < OTP_RESEND_COOLDOWN_SECONDS:
                        return {
                            "ok": False,
                            "message": "Please wait a minute before requesting another code.",
                        }
                except ValueError:
                    pass

            row = con.execute(
                "SELECT id, is_active FROM users WHERE email = ?", (email,),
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
                    con, action="otp.role_mismatch_request",
                    actor_user_id=row["id"], detail=f"{email[:60]} want={role_intent} have={actual_role}",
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
                "(email, role_intent, code_hash, salt, created_at, expires_at) "
                "VALUES (?,?,?,?,?,?)",
                (email, role_intent, digest, salt, _iso(now), _iso(exp)),
            )
            con.commit()

        sender = send_fn or send_otp_email
        try:
            channel = sender(
                to_email=email,
                code=code,
                role_label=ROLE_LABELS.get(role_intent, role_intent),
                settings=settings,
            )
        except Exception as exc:
            with closing(self._conn()) as con:
                self._log(con, action="otp.send_failed", detail=f"{email[:60]}:{str(exc)[:200]}")
                con.commit()
            return {"ok": False, "message": str(exc)}

        with closing(self._conn()) as con:
            self._log(
                con, action="otp.sent", detail=f"{email[:60]} via={channel or 'custom'}",
                actor_user_id=row["id"], actor_role=role_intent,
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
        """Verify OTP + role intent against server role. Returns session payload or None."""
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
                "ORDER BY id DESC LIMIT 1",
                (email,),
            ).fetchone()
            ok = False
            user_id = None
            if challenge is not None:
                try:
                    exp = datetime.fromisoformat(challenge["expires_at"])
                except ValueError:
                    exp = _utc_now() - timedelta(seconds=1)
                if exp.tzinfo is None:
                    exp = exp.replace(tzinfo=timezone.utc)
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
                            "SELECT id, is_active FROM users WHERE email = ?", (email,),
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
                                con, action="otp.role_mismatch",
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
                con, action="login.success", actor_user_id=user_id,
                actor_role=(payload or {}).get("role"), detail=f"otp:{email[:80]}",
            )
            con.commit()
            if not payload:
                return None
            payload["session_id"] = session_id
            payload["expires_at"] = expires_at
            return payload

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
