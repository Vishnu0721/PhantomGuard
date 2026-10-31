"""Streamlit authorization helpers (Phase 0). Server-side checks — hiding nav is not enough."""

from __future__ import annotations

from typing import Any

import pandas as pd
import streamlit as st

from components.data import get_identity_store
from src.auth import (
    ADMIN,
    PAGE_PERMISSION,
    PERM_EXPORT_AUDITS,
    PERM_RECORD_INSPECTION,
    ROLE_LABELS,
    STORE_MANAGER,
    has_permission,
)
from src.config import env


def get_current_user() -> dict[str, Any] | None:
    """Re-validate session against the identity DB (do not trust session_state alone)."""
    sid = st.session_state.get("pg_session_id")
    if not sid:
        st.session_state.pop("pg_user", None)
        return None
    store = get_identity_store()
    user = store.validate_session(str(sid))
    if not user:
        st.session_state.pop("pg_session_id", None)
        st.session_state.pop("pg_user", None)
        return None
    # Keep a copy for UI labels; authorization always re-reads role/stores from `user`.
    st.session_state["pg_user"] = {
        "id": user["id"],
        "email": user["email"],
        "display_name": user["display_name"],
        "role": user["role"],
    }
    return user


def require_authentication(*, bootstrap_hint: str | None = None) -> dict[str, Any]:
    from components.landing import render_landing
    from components.login_ui import render_login
    from src.email_otp import smtp_settings_from_env

    user = get_current_user()
    if user:
        return user
    # Prefer an explicit hint; otherwise re-check empty-DB / env bootstrap state.
    hint = bootstrap_hint
    if hint is None:
        hint = ensure_bootstrap_admin()
        if hint is None and get_identity_store().count_users() == 0:
            hint = "EMPTY_NEED_PROVISION"

    # Landing first (WIOT-style). Sign in is top-right — not the first screen.
    if not st.session_state.get("pg_show_login"):
        mail = smtp_settings_from_env()
        ready = bool(mail.get("noteify_api_key") or mail.get("smtp_ready") or mail.get("resend_api_key"))
        if mail.get("needs_gmail_app_password") and not (mail.get("noteify_api_key") or mail.get("resend_api_key")):
            label = "Mail needs App Password"
        elif ready:
            label = "Mail ready"
        else:
            label = "Mail setup needed"
        render_landing(smtp_ready=ready, mail_label=label)
        st.stop()
        raise RuntimeError("unreachable")  # pragma: no cover

    render_login(bootstrap_hint=hint)
    st.stop()
    raise RuntimeError("unreachable")  # pragma: no cover


def require_permission(user: dict[str, Any] | None, perm: str) -> None:
    if not user or not has_permission(user.get("role", ""), perm):
        st.error("You do not have permission for this action.")
        st.stop()


def require_role(user: dict[str, Any] | None, *roles: str) -> None:
    if not user or user.get("role") not in roles:
        st.error("You do not have permission for this page.")
        st.stop()


def require_page(user: dict[str, Any] | None, page_key: str) -> None:
    perm = PAGE_PERMISSION.get(page_key)
    if not perm:
        st.error("Unknown page.")
        st.stop()
    require_permission(user, perm)


def get_authorized_store_ids(user: dict[str, Any] | None) -> list[str] | None:
    """None = all stores; [] = none; else explicit allow-list."""
    return get_identity_store().authorized_store_ids(user)


def require_store_access(user: dict[str, Any] | None, store_id: str) -> None:
    if not get_identity_store().user_may_access_store(user, str(store_id)):
        st.error("You do not have access to this store.")
        st.stop()


def filter_stores_frame(df: pd.DataFrame, user: dict[str, Any] | None) -> pd.DataFrame:
    if df is None or df.empty or "store_id" not in df.columns:
        return df
    scope = get_authorized_store_ids(user)
    if scope is None:
        return df
    if not scope:
        return df.iloc[0:0].copy()
    return df[df["store_id"].astype(str).isin({str(s) for s in scope})].copy()


def needs_store_assignment(user: dict[str, Any] | None) -> bool:
    """True when the user is scoped to stores but has an empty allow-list (typical after self-reg)."""
    if not user:
        return False
    scope = get_authorized_store_ids(user)
    return isinstance(scope, list) and len(scope) == 0


def render_no_store_access_gate(user: dict[str, Any] | None, *, page_title: str) -> None:
    """Phase 4 — honest empty state for self-registered SM/LP with no stores yet.

    Call after require_page / pipeline_ready. Stops the page when assignment is missing.
    """
    from components.ui import setup_page

    if not needs_store_assignment(user):
        return
    setup_page(page_title)
    st.warning(
        "**No stores assigned to your account yet.**\n\n"
        "Your email is verified, but an **Administrator** must assign store access "
        "under **User Administration** before the queue, inspections, and store pages "
        "show data. This is intentional — self-registration never grants all stores."
    )
    st.info(
        f"Signed in as **{role_label(user)}** · `{user.get('email', '')}`. "
        "Ask your admin to open User Administration → your account → Stores → Save."
    )
    st.stop()


def can_record_inspection(user: dict[str, Any] | None) -> bool:
    return bool(user) and has_permission(user.get("role", ""), PERM_RECORD_INSPECTION)


def can_export_audits(user: dict[str, Any] | None) -> bool:
    return bool(user) and has_permission(user.get("role", ""), PERM_EXPORT_AUDITS)


def can_manage_users(user: dict[str, Any] | None) -> bool:
    return bool(user) and user.get("role") == ADMIN


def role_label(user: dict[str, Any] | None) -> str:
    if not user:
        return ""
    return ROLE_LABELS.get(user.get("role", ""), user.get("role", ""))


def sign_out() -> None:
    sid = st.session_state.get("pg_session_id")
    user = st.session_state.get("pg_user") or {}
    try:
        get_identity_store().logout(
            sid,
            user_id=user.get("id"),
            role=user.get("role"),
        )
    except Exception as exc:
        import logging

        logging.getLogger(__name__).warning("logout cleanup failed: %s", exc)
    st.session_state.pop("pg_session_id", None)
    st.session_state.pop("pg_user", None)
    st.session_state.pop("pg_pin_ok", None)


def ensure_bootstrap_admin() -> str | None:
    """If auth DB empty and env admin credentials set, create first administrator.

    Prefer Create account (first Admin + email OTP) or `scripts/provision_admin.py`.
    Env bootstrap password is only a one-time seed hash — day-to-day login uses password
    or optional Code OTP after the account exists.
    """
    store = get_identity_store()
    if store.count_users() > 0:
        return None
    email = (env("PHANTOMGUARD_ADMIN_EMAIL") or "").strip().lower()
    password = env("PHANTOMGUARD_ADMIN_PASSWORD") or ""
    if not email or "@" not in email or email.endswith(".local"):
        return "EMPTY_NEED_PROVISION"
    if not password or len(password) < 10:
        return "EMPTY_NEED_PROVISION"
    try:
        from src.auth import bootstrap_admin_if_empty

        bootstrap_admin_if_empty(store, email=email, password=password, display_name="Administrator")
        return None
    except Exception as exc:
        return str(exc)


# Re-exports for clarity
__all__ = [
    "ADMIN",
    "STORE_MANAGER",
    "get_current_user",
    "require_authentication",
    "require_permission",
    "require_role",
    "require_page",
    "get_authorized_store_ids",
    "require_store_access",
    "filter_stores_frame",
    "needs_store_assignment",
    "render_no_store_access_gate",
    "can_record_inspection",
    "can_export_audits",
    "can_manage_users",
    "role_label",
    "sign_out",
    "ensure_bootstrap_admin",
]
