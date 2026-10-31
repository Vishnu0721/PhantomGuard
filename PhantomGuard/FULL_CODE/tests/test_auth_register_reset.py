"""Phase 2–5 — self-register + password-reset OTP APIs (incl. rate limits)."""

from __future__ import annotations

import src.email_otp as email_otp
from src.auth import ADMIN, STORE_MANAGER, IdentityStore


def _store(tmp_path, **kw):
    return IdentityStore(tmp_path / "auth.db", session_hours=1, max_failures=5, lockout_minutes=15, **kw)


def _env():
    return {
        "PHANTOMGUARD_SMTP_HOST": "smtp.test.local",
        "PHANTOMGUARD_SMTP_FROM": "noreply@acme-retail.com",
        "PHANTOMGUARD_SMTP_USER": "noreply@acme-retail.com",
        "PHANTOMGUARD_SMTP_PASSWORD": "not-a-placeholder-secret",
    }


def test_register_otp_creates_user_and_password_login(tmp_path):
    store = _store(tmp_path)
    captured = {}

    def fake_send(*, to_email, code, role_label, settings=None, purpose=None):
        captured["to"] = to_email
        captured["code"] = code
        captured["purpose"] = purpose
        return "smtp"

    res = store.start_registration(
        email="sm@newco.com",
        password="SecurePass1",
        display_name="Sam Manager",
        role=STORE_MANAGER,
        send_fn=fake_send,
        env=_env(),
    )
    assert res["ok"] is True
    assert captured["to"] == "sm@newco.com"
    assert captured["purpose"] == "register"
    assert len(captured["code"]) == 6

    done = store.verify_registration("sm@newco.com", captured["code"])
    assert done["ok"] is True
    user = store.authenticate("sm@newco.com", "SecurePass1", role_intent=STORE_MANAGER)
    assert user is not None
    assert user["role"] == STORE_MANAGER
    assert user["store_ids"] == []
    assert store.authorized_store_ids(user) == []


def test_register_admin_only_when_empty(tmp_path):
    store = _store(tmp_path)
    codes = []

    def fake_send(*, to_email, code, role_label, settings=None, purpose=None):
        codes.append(code)
        return "smtp"

    first = store.start_registration(
        email="admin1@co.com",
        password="AdminPass12",
        display_name="A1",
        role=ADMIN,
        send_fn=fake_send,
        env=_env(),
    )
    assert first["ok"] is True
    assert store.verify_registration("admin1@co.com", codes[-1])["ok"] is True

    second = store.start_registration(
        email="admin2@co.com",
        password="AdminPass12",
        display_name="A2",
        role=ADMIN,
        send_fn=fake_send,
        env=_env(),
    )
    assert second["ok"] is False
    assert "already exists" in second["message"].lower() or "administrator" in second["message"].lower()


def test_register_otp_goes_to_request_email(tmp_path):
    store = _store(tmp_path)
    tos = []

    def fake_send(*, to_email, code, role_label, settings=None, purpose=None):
        tos.append(to_email)
        return "smtp"

    store.start_registration(
        email="alice@x.com",
        password="SecurePass1",
        display_name="Alice",
        role=STORE_MANAGER,
        send_fn=fake_send,
        env=_env(),
    )
    store.start_registration(
        email="bob@y.com",
        password="SecurePass1",
        display_name="Bob",
        role=STORE_MANAGER,
        send_fn=fake_send,
        env=_env(),
    )
    assert tos == ["alice@x.com", "bob@y.com"]


def test_password_reset_flow(tmp_path):
    store = _store(tmp_path)
    store.create_user(
        email="mgr@co.com",
        password="OldPass1234",
        display_name="Mgr",
        role=STORE_MANAGER,
        store_ids=["S1"],
        actor_role="bootstrap",
    )
    codes = []

    def fake_send(*, to_email, code, role_label, settings=None, purpose=None):
        codes.append((to_email, code, purpose))
        return "smtp"

    start = store.start_password_reset(
        email="mgr@co.com",
        role_intent=STORE_MANAGER,
        send_fn=fake_send,
        env=_env(),
    )
    assert start["ok"] is True
    assert codes[-1][0] == "mgr@co.com"
    assert codes[-1][2] == "reset"

    verified = store.verify_password_reset(
        "mgr@co.com",
        codes[-1][1],
        role_intent=STORE_MANAGER,
    )
    assert verified["ok"] is True
    token = verified["reset_token"]
    done = store.complete_password_reset(
        email="mgr@co.com",
        reset_token=token,
        new_password="NewPass1234",
    )
    assert done["ok"] is True
    assert store.authenticate("mgr@co.com", "OldPass1234", role_intent=STORE_MANAGER) is None
    assert store.authenticate("mgr@co.com", "NewPass1234", role_intent=STORE_MANAGER) is not None


def test_register_duplicate_email(tmp_path):
    store = _store(tmp_path)
    store.create_user(
        email="mgr@co.com",
        password="StorePass99",
        display_name="Mgr",
        role=STORE_MANAGER,
        store_ids=["S1"],
        actor_role="bootstrap",
    )

    def fake_send(*, to_email, code, role_label, settings=None, purpose=None):
        return "smtp"

    res = store.start_registration(
        email="mgr@co.com",
        password="SecurePass1",
        display_name="X",
        role=STORE_MANAGER,
        send_fn=fake_send,
        env=_env(),
    )
    assert res["ok"] is False
    assert "already exists" in res["message"].lower()


def test_rate_limit_register_cooldown(tmp_path, monkeypatch):
    """Immediate second register OTP for same email hits resend cooldown."""
    monkeypatch.setattr(email_otp, "OTP_RESEND_COOLDOWN_SECONDS", 60)
    store = _store(tmp_path)
    sends = []

    def fake_send(*, to_email, code, role_label, settings=None, purpose=None):
        sends.append(code)
        return "smtp"

    first = store.start_registration(
        email="sm@rate.com",
        password="SecurePass1",
        display_name="Sam",
        role=STORE_MANAGER,
        send_fn=fake_send,
        env=_env(),
    )
    assert first["ok"] is True
    assert len(sends) == 1

    second = store.start_registration(
        email="sm@rate.com",
        password="SecurePass1",
        display_name="Sam",
        role=STORE_MANAGER,
        send_fn=fake_send,
        env=_env(),
    )
    assert second["ok"] is False
    assert "wait" in second["message"].lower() or "minute" in second["message"].lower()
    assert len(sends) == 1


def test_rate_limit_register_max_sends(tmp_path, monkeypatch):
    """After OTP_SEND_MAX_PER_WINDOW successful sends, further requests are blocked."""
    monkeypatch.setattr(email_otp, "OTP_RESEND_COOLDOWN_SECONDS", 0)
    monkeypatch.setattr(email_otp, "OTP_SEND_MAX_PER_WINDOW", 3)
    store = _store(tmp_path)
    sends = []

    def fake_send(*, to_email, code, role_label, settings=None, purpose=None):
        sends.append(code)
        return "smtp"

    for _i in range(3):
        res = store.start_registration(
            email="sm@max.com",
            password="SecurePass1",
            display_name="Sam",
            role=STORE_MANAGER,
            send_fn=fake_send,
            env=_env(),
        )
        assert res["ok"] is True, res

    blocked = store.start_registration(
        email="sm@max.com",
        password="SecurePass1",
        display_name="Sam",
        role=STORE_MANAGER,
        send_fn=fake_send,
        env=_env(),
    )
    assert blocked["ok"] is False
    assert "too many" in blocked["message"].lower() or "wait" in blocked["message"].lower()
    assert len(sends) == 3


def test_register_send_fail_invalidates_otp_keeps_pending(tmp_path):
    """Noteify/send failure: OTP consumed; registration_requests stays email_pending; no user."""
    store = _store(tmp_path)

    def boom(*, to_email, code, role_label, settings=None, purpose=None, display_name=""):
        raise RuntimeError("Noteify rejected the send (401)")

    res = store.start_registration(
        email="new@co.com",
        password="SecurePass1",
        display_name="Sam",
        role=STORE_MANAGER,
        send_fn=boom,
        env=_env(),
    )
    assert res["ok"] is False
    assert "not delivered" in res["message"].lower() or "noteify" in res["message"].lower()

    import sqlite3
    from contextlib import closing

    with closing(sqlite3.connect(store.db_path)) as con:
        con.row_factory = sqlite3.Row
        pending = con.execute(
            "SELECT status FROM registration_requests WHERE email = ?",
            ("new@co.com",),
        ).fetchone()
        open_otp = con.execute(
            "SELECT COUNT(*) AS n FROM otp_challenges WHERE email = ? AND purpose = 'register' AND consumed_at IS NULL",
            ("new@co.com",),
        ).fetchone()["n"]
        users = con.execute("SELECT COUNT(*) AS n FROM users WHERE email = ?", ("new@co.com",)).fetchone()["n"]
    assert pending is not None and pending["status"] == "email_pending"
    assert int(open_otp) == 0
    assert int(users) == 0

    # Resend from pending (no password re-entry) after fixing mail.
    codes = []

    def fake_send(*, to_email, code, role_label, settings=None, purpose=None, display_name=""):
        codes.append(code)
        return "noteify"

    again = store.resend_registration_otp("new@co.com", send_fn=fake_send, env=_env())
    assert again["ok"] is True
    done = store.verify_registration("new@co.com", codes[-1])
    assert done["ok"] is True
    assert store.authenticate("new@co.com", "SecurePass1", role_intent=STORE_MANAGER) is not None


def test_admin_assigns_stores_after_self_register(tmp_path):
    store = _store(tmp_path)
    codes = []

    def fake_send(*, to_email, code, role_label, settings=None, purpose=None):
        codes.append(code)
        return "smtp"

    store.start_registration(
        email="sm@newco.com",
        password="SecurePass1",
        display_name="Sam",
        role=STORE_MANAGER,
        send_fn=fake_send,
        env=_env(),
    )
    store.verify_registration("sm@newco.com", codes[-1])
    user = store.authenticate("sm@newco.com", "SecurePass1", role_intent=STORE_MANAGER)
    assert store.authorized_store_ids(user) == []

    store.set_store_access(
        user["id"],
        ["S1", "S2"],
        actor_user_id="admin-test",
        actor_role=ADMIN,
    )
    user = store.authenticate("sm@newco.com", "SecurePass1", role_intent=STORE_MANAGER)
    assert store.authorized_store_ids(user) == ["S1", "S2"]
