"""Phase 0 identity / RBAC tests (Argon2id, sessions, store scope, escalation guards)."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta

import pytest

from src.auth import (
    ADMIN,
    LP_MANAGER,
    OTP_PURPOSE_LOGIN,
    PAGE_PERMISSION,
    PERM_EXPORT_AUDITS,
    PERM_MANAGE_USERS,
    PERM_RECORD_INSPECTION,
    ROLES,
    STORE_MANAGER,
    IdentityStore,
    bootstrap_admin_if_empty,
    has_permission,
    hash_password,
    verify_password,
)
from src.loss_review import LossReviewStore, SelfApprovalError


def _store(tmp_path, **kw):
    return IdentityStore(tmp_path / "auth.db", session_hours=1, max_failures=3, lockout_minutes=15, **kw)


def test_password_hash_verification():
    h = hash_password("CorrectHorse-1")
    assert h != "CorrectHorse-1"
    assert verify_password("CorrectHorse-1", h)
    assert not verify_password("wrong", h)


def test_valid_login(tmp_path):
    store = _store(tmp_path)
    store.create_user(
        email="mgr@example.com",
        password="StorePass-99",
        display_name="Mgr",
        role=STORE_MANAGER,
        store_ids=["S1"],
        actor_role="bootstrap",
    )
    user = store.authenticate("mgr@example.com", "StorePass-99")
    assert user is not None
    assert user["role"] == STORE_MANAGER
    assert user["session_id"]
    assert store.validate_session(user["session_id"])["email"] == "mgr@example.com"


def test_floor_pilot_short_password_and_role_intent(tmp_path):
    """Legacy short floor passwords still authenticate; role_intent must match."""
    store = _store(tmp_path)
    store.create_user(
        email="sm@example.com",
        password="1234",
        display_name="SM",
        role=STORE_MANAGER,
        store_ids=["S1"],
        actor_role="bootstrap",
    )
    ok = store.authenticate("sm@example.com", "1234", role_intent=STORE_MANAGER)
    assert ok is not None and ok["role"] == STORE_MANAGER
    bad_role = store.authenticate("sm@example.com", "1234", role_intent=ADMIN)
    assert bad_role is None
    with pytest.raises(ValueError):
        store.create_user(
            email="admin2@example.com",
            password="1234",
            display_name="A",
            role=ADMIN,
            store_ids=[],
            actor_role="bootstrap",
        )
    with pytest.raises(ValueError):
        store.create_user(
            email="lp@example.com",
            password="LossPass-99",
            display_name="LP",
            role=LP_MANAGER,
            store_ids=["S1"],
            actor_role="bootstrap",
        )


def test_invalid_login(tmp_path):
    store = _store(tmp_path)
    store.create_user(
        email="mgr@example.com",
        password="StorePass-99",
        display_name="Mgr",
        role=STORE_MANAGER,
        store_ids=["S1"],
        actor_role="bootstrap",
    )
    assert store.authenticate("mgr@example.com", "wrong-password") is None
    assert store.authenticate("nobody@example.com", "StorePass-99") is None


def test_inactive_account_rejection(tmp_path):
    store = _store(tmp_path)
    admin = store.create_user(
        email="admin@example.com",
        password="AdminPass-99",
        display_name="Admin",
        role=ADMIN,
        actor_role="bootstrap",
    )
    uid = store.create_user(
        email="mgr@example.com",
        password="StorePass-99",
        display_name="Mgr",
        role=STORE_MANAGER,
        store_ids=["S1"],
        actor_user_id=admin,
        actor_role=ADMIN,
    )
    store.deactivate_user(uid, actor_user_id=admin, actor_role=ADMIN)
    assert store.authenticate("mgr@example.com", "StorePass-99") is None


def test_administrator_permissions(tmp_path):
    store = _store(tmp_path)
    bootstrap_admin_if_empty(store, email="admin@example.com", password="AdminPass-99")
    user = store.authenticate("admin@example.com", "AdminPass-99")
    assert has_permission(user["role"], PERM_MANAGE_USERS)
    assert has_permission(user["role"], PERM_EXPORT_AUDITS)
    assert store.authorized_store_ids(user) is None  # all stores
    assert PAGE_PERMISSION["admin_users"] == PERM_MANAGE_USERS
    assert "shrink_review" not in PAGE_PERMISSION
    assert LP_MANAGER not in ROLES


def test_store_manager_permissions(tmp_path):
    store = _store(tmp_path)
    store.create_user(
        email="mgr@example.com",
        password="StorePass-99",
        display_name="Mgr",
        role=STORE_MANAGER,
        store_ids=["S1", "S2"],
        actor_role="bootstrap",
    )
    user = store.authenticate("mgr@example.com", "StorePass-99")
    assert has_permission(user["role"], PERM_RECORD_INSPECTION)
    assert not has_permission(user["role"], PERM_MANAGE_USERS)
    assert not has_permission(user["role"], PERM_EXPORT_AUDITS)
    assert not has_permission(user["role"], PAGE_PERMISSION["model_evaluation"])
    assert store.authorized_store_ids(user) == ["S1", "S2"]


def test_retired_lp_cannot_be_created_or_sign_in(tmp_path):
    store = _store(tmp_path)
    with pytest.raises(ValueError):
        store.create_user(
            email="lp@example.com",
            password="LossPass-99",
            display_name="LP",
            role=LP_MANAGER,
            store_ids=["S1"],
            actor_role="bootstrap",
        )


def test_cross_store_access_denial(tmp_path):
    store = _store(tmp_path)
    store.create_user(
        email="mgr@example.com",
        password="StorePass-99",
        display_name="Mgr",
        role=STORE_MANAGER,
        store_ids=["S1"],
        actor_role="bootstrap",
    )
    user = store.authenticate("mgr@example.com", "StorePass-99")
    assert not store.user_may_access_store(user, "S2")
    assert store.authorized_store_ids(user) == ["S1"]


def test_unauthorized_page_permission_matrix():
    assert not has_permission(STORE_MANAGER, PAGE_PERMISSION["admin_users"])
    assert not has_permission(STORE_MANAGER, PAGE_PERMISSION["model_evaluation"])
    assert has_permission(ADMIN, PAGE_PERMISSION["admin_users"])
    assert has_permission(ADMIN, PAGE_PERMISSION["physical_inspection"])


def test_session_expiration_and_logout(tmp_path):
    store = IdentityStore(tmp_path / "auth2.db", session_hours=8)
    store.create_user(
        email="mgr@example.com",
        password="StorePass-99",
        display_name="Mgr",
        role=STORE_MANAGER,
        store_ids=["S1"],
        actor_role="bootstrap",
    )
    user = store.authenticate("mgr@example.com", "StorePass-99")
    sid = user["session_id"]
    assert store.validate_session(sid) is not None
    store.logout(sid, user_id=user["id"], role=user["role"])
    assert store.validate_session(sid) is None


def test_session_expires_when_past_due(tmp_path):
    store = _store(tmp_path)
    store.create_user(
        email="mgr@example.com",
        password="StorePass-99",
        display_name="Mgr",
        role=STORE_MANAGER,
        store_ids=["S1"],
        actor_role="bootstrap",
    )
    user = store.authenticate("mgr@example.com", "StorePass-99")
    sid = user["session_id"]
    # Force-expire the session row
    past = (datetime.now(UTC) - timedelta(hours=1)).replace(microsecond=0).isoformat()
    import sqlite3
    from contextlib import closing

    with closing(sqlite3.connect(store.db_path)) as con:
        con.execute("UPDATE sessions SET expires_at = ? WHERE session_id = ?", (past, sid))
        con.commit()
    assert store.validate_session(sid) is None


def test_auth_audit_events(tmp_path):
    store = _store(tmp_path)
    store.create_user(
        email="mgr@example.com",
        password="StorePass-99",
        display_name="Mgr",
        role=STORE_MANAGER,
        store_ids=["S1"],
        actor_role="bootstrap",
    )
    store.authenticate("mgr@example.com", "bad")
    store.authenticate("mgr@example.com", "StorePass-99")
    import sqlite3
    from contextlib import closing

    with closing(sqlite3.connect(store.db_path)) as con:
        actions = [r[0] for r in con.execute("SELECT action FROM auth_audit_logs ORDER BY id").fetchall()]
    assert "user.create" in actions
    assert "login.failure" in actions
    assert "login.success" in actions


def test_prevention_of_role_escalation(tmp_path):
    store = _store(tmp_path)
    admin = store.create_user(
        email="admin@example.com",
        password="AdminPass-99",
        display_name="Admin",
        role=ADMIN,
        actor_role="bootstrap",
    )
    mgr = store.create_user(
        email="mgr@example.com",
        password="StorePass-99",
        display_name="Mgr",
        role=STORE_MANAGER,
        store_ids=["S1"],
        actor_user_id=admin,
        actor_role=ADMIN,
    )
    with pytest.raises(PermissionError):
        store.create_user(
            email="evil@example.com",
            password="EvilPass-99",
            display_name="Evil",
            role=ADMIN,
            store_ids=[],
            actor_user_id=mgr,
            actor_role=STORE_MANAGER,
        )
    with pytest.raises(PermissionError):
        store.set_role(mgr, ADMIN, actor_user_id=mgr, actor_role=STORE_MANAGER)


def test_self_approval_blocked(tmp_path):
    reviews = LossReviewStore(tmp_path / "audit.db")
    uid = "user-same"
    with pytest.raises(SelfApprovalError):
        reviews.record(
            audit_id=1,
            alert_date="2026-01-01",
            store_id="S1",
            sku_id="SKU1",
            decision="approve",
            reason="Looks like theft",
            reviewer_user_id=uid,
            reviewer_role=ADMIN,
            prior_inspector_user_id=uid,
            prior_inspector_name="Same Person",
        )
    rid = reviews.record(
        audit_id=1,
        alert_date="2026-01-01",
        store_id="S1",
        sku_id="SKU1",
        decision="approve",
        reason="Confirmed shortage after dual count",
        reviewer_user_id="admin-other",
        reviewer_role=ADMIN,
        prior_inspector_user_id=uid,
        prior_inspector_name="Mgr",
    )
    assert rid >= 1
    # Original path: no silent mutation API — table is append-only inserts only.


def test_login_rate_limit_lockout(tmp_path):
    store = IdentityStore(tmp_path / "auth.db", max_failures=3, lockout_minutes=15)
    store.create_user(
        email="mgr@example.com",
        password="StorePass-99",
        display_name="Mgr",
        role=STORE_MANAGER,
        store_ids=["S1"],
        actor_role="bootstrap",
    )
    for _ in range(3):
        assert store.authenticate("mgr@example.com", "bad") is None
    # Even with correct password, locked out
    assert store.authenticate("mgr@example.com", "StorePass-99") is None


def test_unauthorized_admin_write_denied(tmp_path):
    store = _store(tmp_path)
    store.create_user(
        email="mgr@example.com",
        password="StorePass-99",
        display_name="Mgr",
        role=STORE_MANAGER,
        store_ids=["S1"],
        actor_role="bootstrap",
    )
    with pytest.raises(PermissionError):
        store.set_store_access("any", ["S9"], actor_user_id="mgr", actor_role=STORE_MANAGER)
    with pytest.raises(PermissionError):
        store.deactivate_user("any", actor_user_id="mgr", actor_role=STORE_MANAGER)


def test_audits_have_no_silent_update_api():
    from src.audit_service import AuditStore

    # Inspection history is append-only: store exposes record/all/latest — no update/delete.
    assert not hasattr(AuditStore, "update")
    assert not hasattr(AuditStore, "delete")
    assert not hasattr(AuditStore, "overwrite")


def test_email_otp_login_and_role_intent(tmp_path):
    store = _store(tmp_path)
    store.create_user(
        email="mgr@company.com",
        password="StorePass-99",
        display_name="Mgr",
        role=STORE_MANAGER,
        store_ids=["S1"],
        actor_role="bootstrap",
    )
    captured = {}

    def fake_send(*, to_email, code, role_label, settings=None):
        captured["to"] = to_email
        captured["code"] = code
        captured["role_label"] = role_label
        return "smtp"

    env = {
        "PHANTOMGUARD_SMTP_HOST": "smtp.test.local",
        "PHANTOMGUARD_SMTP_FROM": "noreply@acme-retail.com",
        "PHANTOMGUARD_SMTP_USER": "noreply@acme-retail.com",
        "PHANTOMGUARD_SMTP_PASSWORD": "not-a-placeholder-secret",
    }
    # Unknown account must not pretend a code was sent
    missing = store.request_email_otp(
        "nobody@company.com",
        role_intent=STORE_MANAGER,
        send_fn=fake_send,
        env=env,
    )
    assert missing["ok"] is False
    assert "No active" in missing["message"]

    # Wrong role before send
    wrong = store.request_email_otp(
        "mgr@company.com",
        role_intent=ADMIN,
        send_fn=fake_send,
        env=env,
    )
    assert wrong["ok"] is False
    assert "registered as" in wrong["message"]

    res = store.request_email_otp(
        "mgr@company.com",
        role_intent=STORE_MANAGER,
        send_fn=fake_send,
        env=env,
    )
    assert res["ok"] is True
    assert captured["code"] and len(captured["code"]) == 6
    assert "sent" in res["message"].lower()

    user = store.verify_email_otp(
        "mgr@company.com",
        captured["code"],
        role_intent=STORE_MANAGER,
    )
    assert user is not None
    assert user["role"] == STORE_MANAGER
    assert user["session_id"]


def test_otp_schema_phase1_on_fresh_db(tmp_path):
    store = _store(tmp_path)
    info = store.otp_schema_info()
    assert info["has_purpose"] is True
    assert info["has_payload_json"] is True
    assert "login" in info["purposes_supported"]
    assert "register" in info["purposes_supported"]
    assert "reset" in info["purposes_supported"]


def test_otp_schema_migrates_legacy_table(tmp_path):
    """Existing auth.db without purpose/payload_json gains columns on open."""
    db = tmp_path / "legacy_auth.db"
    with closing(sqlite3.connect(db)) as con:
        con.executescript(
            """
            CREATE TABLE roles (code TEXT PRIMARY KEY, label TEXT NOT NULL);
            CREATE TABLE users (
                id TEXT PRIMARY KEY, email TEXT NOT NULL UNIQUE,
                display_name TEXT NOT NULL, password_hash TEXT NOT NULL,
                is_active INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL,
                deactivated_at TEXT, created_by TEXT
            );
            CREATE TABLE user_roles (
                user_id TEXT NOT NULL, role_code TEXT NOT NULL,
                PRIMARY KEY (user_id, role_code)
            );
            CREATE TABLE user_store_access (
                user_id TEXT NOT NULL, store_id TEXT NOT NULL,
                PRIMARY KEY (user_id, store_id)
            );
            CREATE TABLE sessions (
                session_id TEXT PRIMARY KEY, user_id TEXT NOT NULL,
                created_at TEXT NOT NULL, expires_at TEXT NOT NULL, revoked_at TEXT
            );
            CREATE TABLE login_attempts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                email TEXT NOT NULL, attempted_at TEXT NOT NULL,
                success INTEGER NOT NULL, ip_hint TEXT
            );
            CREATE TABLE auth_audit_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT NOT NULL, actor_user_id TEXT, actor_role TEXT,
                action TEXT NOT NULL, target_user_id TEXT, store_id TEXT, detail TEXT
            );
            CREATE TABLE otp_challenges (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                email TEXT NOT NULL, role_intent TEXT NOT NULL,
                code_hash TEXT NOT NULL, salt TEXT NOT NULL,
                created_at TEXT NOT NULL, expires_at TEXT NOT NULL,
                consumed_at TEXT, attempts INTEGER NOT NULL DEFAULT 0
            );
            """
        )
        con.commit()
    store = IdentityStore(db)
    info = store.otp_schema_info()
    assert info["has_purpose"] is True
    assert info["has_payload_json"] is True


def test_login_otp_persists_purpose_login(tmp_path):
    store = _store(tmp_path)
    store.create_user(
        email="mgr@company.com",
        password="StorePass-99",
        display_name="Mgr",
        role=STORE_MANAGER,
        store_ids=["S1"],
        actor_role="bootstrap",
    )
    env = {
        "PHANTOMGUARD_SMTP_HOST": "smtp.test.local",
        "PHANTOMGUARD_SMTP_FROM": "noreply@acme-retail.com",
        "PHANTOMGUARD_SMTP_USER": "noreply@acme-retail.com",
        "PHANTOMGUARD_SMTP_PASSWORD": "not-a-placeholder-secret",
    }

    def fake_send(*, to_email, code, role_label, settings=None):
        return "smtp"

    assert (
        store.request_email_otp(
            "mgr@company.com",
            role_intent=STORE_MANAGER,
            send_fn=fake_send,
            env=env,
        )["ok"]
        is True
    )
    with closing(sqlite3.connect(store.db_path)) as con:
        row = con.execute("SELECT purpose, payload_json FROM otp_challenges ORDER BY id DESC LIMIT 1").fetchone()
    assert row[0] == OTP_PURPOSE_LOGIN
    assert row[1] is None


def test_email_otp_requires_smtp_config(tmp_path):
    store = _store(tmp_path)
    store.create_user(
        email="mgr@company.com",
        password="StorePass-99",
        display_name="Mgr",
        role=STORE_MANAGER,
        store_ids=["S1"],
        actor_role="bootstrap",
    )
    # Explicit empty override beats developer FULL_CODE/.env Resend/SMTP keys.
    blank = {
        "PHANTOMGUARD_SMTP_HOST": "",
        "PHANTOMGUARD_SMTP_USER": "",
        "PHANTOMGUARD_SMTP_PASSWORD": "",
        "PHANTOMGUARD_SMTP_FROM": "",
        "PHANTOMGUARD_RESEND_API_KEY": "",
        "PHANTOMGUARD_RESEND_FROM": "",
        "PHANTOMGUARD_NOTEIFY_API_KEY": "",
        "PHANTOMGUARD_NOTEIFY_URL": "",
    }
    res = store.request_email_otp("mgr@company.com", role_intent=STORE_MANAGER, env=blank)
    assert res["ok"] is False
    msg = res["message"].lower()
    assert "not configured" in msg or "smtp" in msg or ".env" in msg or "resend" in msg
