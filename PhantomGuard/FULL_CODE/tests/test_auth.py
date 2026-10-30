"""Phase 0 identity / RBAC tests (Argon2id, sessions, store scope, escalation guards)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from src.auth import (
    ADMIN,
    LP_MANAGER,
    PAGE_PERMISSION,
    PERM_MANAGE_USERS,
    PERM_RECORD_INSPECTION,
    PERM_REVIEW_LOSS,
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
        email="mgr@example.com", password="StorePass-99", display_name="Mgr",
        role=STORE_MANAGER, store_ids=["S1"], actor_role="bootstrap",
    )
    user = store.authenticate("mgr@example.com", "StorePass-99")
    assert user is not None
    assert user["role"] == STORE_MANAGER
    assert user["session_id"]
    assert store.validate_session(user["session_id"])["email"] == "mgr@example.com"


def test_floor_pilot_short_password_and_role_intent(tmp_path):
    """Store Manager / LP may use short pilot passwords; role_intent must match."""
    store = _store(tmp_path)
    store.create_user(
        email="sm@example.com", password="1234", display_name="SM",
        role=STORE_MANAGER, store_ids=["S1"], actor_role="bootstrap",
    )
    ok = store.authenticate("sm@example.com", "1234", role_intent=STORE_MANAGER)
    assert ok is not None and ok["role"] == STORE_MANAGER
    bad_role = store.authenticate("sm@example.com", "1234", role_intent=LP_MANAGER)
    assert bad_role is None
    with pytest.raises(ValueError):
        store.create_user(
            email="admin2@example.com", password="1234", display_name="A",
            role=ADMIN, store_ids=[], actor_role="bootstrap",
        )


def test_invalid_login(tmp_path):
    store = _store(tmp_path)
    store.create_user(
        email="mgr@example.com", password="StorePass-99", display_name="Mgr",
        role=STORE_MANAGER, store_ids=["S1"], actor_role="bootstrap",
    )
    assert store.authenticate("mgr@example.com", "wrong-password") is None
    assert store.authenticate("nobody@example.com", "StorePass-99") is None


def test_inactive_account_rejection(tmp_path):
    store = _store(tmp_path)
    admin = store.create_user(
        email="admin@example.com", password="AdminPass-99", display_name="Admin",
        role=ADMIN, actor_role="bootstrap",
    )
    uid = store.create_user(
        email="mgr@example.com", password="StorePass-99", display_name="Mgr",
        role=STORE_MANAGER, store_ids=["S1"], actor_user_id=admin, actor_role=ADMIN,
    )
    store.deactivate_user(uid, actor_user_id=admin, actor_role=ADMIN)
    assert store.authenticate("mgr@example.com", "StorePass-99") is None


def test_administrator_permissions(tmp_path):
    store = _store(tmp_path)
    bootstrap_admin_if_empty(store, email="admin@example.com", password="AdminPass-99")
    user = store.authenticate("admin@example.com", "AdminPass-99")
    assert has_permission(user["role"], PERM_MANAGE_USERS)
    assert has_permission(user["role"], PERM_REVIEW_LOSS)
    assert store.authorized_store_ids(user) is None  # all stores
    assert PAGE_PERMISSION["admin_users"] == PERM_MANAGE_USERS


def test_store_manager_permissions(tmp_path):
    store = _store(tmp_path)
    store.create_user(
        email="mgr@example.com", password="StorePass-99", display_name="Mgr",
        role=STORE_MANAGER, store_ids=["S1", "S2"], actor_role="bootstrap",
    )
    user = store.authenticate("mgr@example.com", "StorePass-99")
    assert has_permission(user["role"], PERM_RECORD_INSPECTION)
    assert not has_permission(user["role"], PERM_MANAGE_USERS)
    assert not has_permission(user["role"], PERM_REVIEW_LOSS)
    assert not has_permission(user["role"], PAGE_PERMISSION["model_evaluation"])
    assert store.authorized_store_ids(user) == ["S1", "S2"]


def test_lp_manager_permissions(tmp_path):
    store = _store(tmp_path)
    store.create_user(
        email="lp@example.com", password="LossPass-99", display_name="LP",
        role=LP_MANAGER, store_ids=["S1"], actor_role="bootstrap",
    )
    user = store.authenticate("lp@example.com", "LossPass-99")
    assert has_permission(user["role"], PERM_REVIEW_LOSS)
    assert not has_permission(user["role"], PERM_RECORD_INSPECTION)
    assert not has_permission(user["role"], PERM_MANAGE_USERS)
    assert store.user_may_access_store(user, "S1")
    assert not store.user_may_access_store(user, "S9")


def test_cross_store_access_denial(tmp_path):
    store = _store(tmp_path)
    store.create_user(
        email="mgr@example.com", password="StorePass-99", display_name="Mgr",
        role=STORE_MANAGER, store_ids=["S1"], actor_role="bootstrap",
    )
    user = store.authenticate("mgr@example.com", "StorePass-99")
    assert not store.user_may_access_store(user, "S2")
    assert store.authorized_store_ids(user) == ["S1"]


def test_unauthorized_page_permission_matrix():
    assert not has_permission(STORE_MANAGER, PAGE_PERMISSION["admin_users"])
    assert not has_permission(STORE_MANAGER, PAGE_PERMISSION["model_evaluation"])
    assert has_permission(LP_MANAGER, PAGE_PERMISSION["shrink_review"])
    assert has_permission(ADMIN, PAGE_PERMISSION["admin_users"])


def test_session_expiration_and_logout(tmp_path):
    store = IdentityStore(tmp_path / "auth2.db", session_hours=8)
    store.create_user(
        email="mgr@example.com", password="StorePass-99", display_name="Mgr",
        role=STORE_MANAGER, store_ids=["S1"], actor_role="bootstrap",
    )
    user = store.authenticate("mgr@example.com", "StorePass-99")
    sid = user["session_id"]
    assert store.validate_session(sid) is not None
    store.logout(sid, user_id=user["id"], role=user["role"])
    assert store.validate_session(sid) is None


def test_session_expires_when_past_due(tmp_path):
    store = _store(tmp_path)
    store.create_user(
        email="mgr@example.com", password="StorePass-99", display_name="Mgr",
        role=STORE_MANAGER, store_ids=["S1"], actor_role="bootstrap",
    )
    user = store.authenticate("mgr@example.com", "StorePass-99")
    sid = user["session_id"]
    # Force-expire the session row
    past = (datetime.now(timezone.utc) - timedelta(hours=1)).replace(microsecond=0).isoformat()
    import sqlite3
    from contextlib import closing
    with closing(sqlite3.connect(store.db_path)) as con:
        con.execute("UPDATE sessions SET expires_at = ? WHERE session_id = ?", (past, sid))
        con.commit()
    assert store.validate_session(sid) is None


def test_auth_audit_events(tmp_path):
    store = _store(tmp_path)
    store.create_user(
        email="mgr@example.com", password="StorePass-99", display_name="Mgr",
        role=STORE_MANAGER, store_ids=["S1"], actor_role="bootstrap",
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
        email="admin@example.com", password="AdminPass-99", display_name="Admin",
        role=ADMIN, actor_role="bootstrap",
    )
    mgr = store.create_user(
        email="mgr@example.com", password="StorePass-99", display_name="Mgr",
        role=STORE_MANAGER, store_ids=["S1"], actor_user_id=admin, actor_role=ADMIN,
    )
    with pytest.raises(PermissionError):
        store.create_user(
            email="evil@example.com", password="EvilPass-99", display_name="Evil",
            role=ADMIN, store_ids=[], actor_user_id=mgr, actor_role=STORE_MANAGER,
        )
    with pytest.raises(PermissionError):
        store.set_role(mgr, ADMIN, actor_user_id=mgr, actor_role=STORE_MANAGER)


def test_self_approval_blocked(tmp_path):
    reviews = LossReviewStore(tmp_path / "audit.db")
    uid = "user-same"
    with pytest.raises(SelfApprovalError):
        reviews.record(
            audit_id=1, alert_date="2026-01-01", store_id="S1", sku_id="SKU1",
            decision="approve", reason="Looks like theft",
            reviewer_user_id=uid, reviewer_role=LP_MANAGER,
            prior_inspector_user_id=uid, prior_inspector_name="Same Person",
        )
    rid = reviews.record(
        audit_id=1, alert_date="2026-01-01", store_id="S1", sku_id="SKU1",
        decision="approve", reason="Confirmed shortage after dual count",
        reviewer_user_id="lp-other", reviewer_role=LP_MANAGER,
        prior_inspector_user_id=uid, prior_inspector_name="Mgr",
    )
    assert rid >= 1
    # Original path: no silent mutation API — table is append-only inserts only.


def test_login_rate_limit_lockout(tmp_path):
    store = IdentityStore(tmp_path / "auth.db", max_failures=3, lockout_minutes=15)
    store.create_user(
        email="mgr@example.com", password="StorePass-99", display_name="Mgr",
        role=STORE_MANAGER, store_ids=["S1"], actor_role="bootstrap",
    )
    for _ in range(3):
        assert store.authenticate("mgr@example.com", "bad") is None
    # Even with correct password, locked out
    assert store.authenticate("mgr@example.com", "StorePass-99") is None


def test_unauthorized_admin_write_denied(tmp_path):
    store = _store(tmp_path)
    store.create_user(
        email="mgr@example.com", password="StorePass-99", display_name="Mgr",
        role=STORE_MANAGER, store_ids=["S1"], actor_role="bootstrap",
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
        email="mgr@company.com", password="StorePass-99", display_name="Mgr",
        role=STORE_MANAGER, store_ids=["S1"], actor_role="bootstrap",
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
        "nobody@company.com", role_intent=STORE_MANAGER, send_fn=fake_send, env=env,
    )
    assert missing["ok"] is False
    assert "No active" in missing["message"]

    # Wrong role before send
    wrong = store.request_email_otp(
        "mgr@company.com", role_intent=ADMIN, send_fn=fake_send, env=env,
    )
    assert wrong["ok"] is False
    assert "registered as" in wrong["message"]

    res = store.request_email_otp(
        "mgr@company.com", role_intent=STORE_MANAGER, send_fn=fake_send, env=env,
    )
    assert res["ok"] is True
    assert captured["code"] and len(captured["code"]) == 6
    assert "sent" in res["message"].lower()

    user = store.verify_email_otp(
        "mgr@company.com", captured["code"], role_intent=STORE_MANAGER,
    )
    assert user is not None
    assert user["role"] == STORE_MANAGER
    assert user["session_id"]


def test_email_otp_requires_smtp_config(tmp_path):
    store = _store(tmp_path)
    store.create_user(
        email="mgr@company.com", password="StorePass-99", display_name="Mgr",
        role=STORE_MANAGER, store_ids=["S1"], actor_role="bootstrap",
    )
    # Explicit empty override beats developer FULL_CODE/.env Resend/SMTP keys.
    blank = {
        "PHANTOMGUARD_SMTP_HOST": "",
        "PHANTOMGUARD_SMTP_USER": "",
        "PHANTOMGUARD_SMTP_PASSWORD": "",
        "PHANTOMGUARD_SMTP_FROM": "",
        "PHANTOMGUARD_RESEND_API_KEY": "",
        "PHANTOMGUARD_RESEND_FROM": "",
    }
    res = store.request_email_otp("mgr@company.com", role_intent=STORE_MANAGER, env=blank)
    assert res["ok"] is False
    msg = res["message"].lower()
    assert "not configured" in msg or "smtp" in msg or ".env" in msg or "resend" in msg
