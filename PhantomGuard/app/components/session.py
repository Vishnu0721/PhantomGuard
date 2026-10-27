"""Signed-in user for this browser session. Nothing here is written to the audit log."""
from __future__ import annotations

import streamlit as st

from src.auth import INSPECTOR, REVIEWER, ROLE_LABELS

_ROLES = {REVIEWER, INSPECTOR}


def current_user() -> dict | None:
    user = st.session_state.get("pg_user")
    if not isinstance(user, dict) or user.get("role") not in _ROLES or not user.get("username"):
        return None
    return user


def sign_out() -> None:
    st.session_state.pop("pg_user", None)
    st.session_state.pop("pg_pin_ok", None)


def require_login() -> dict:
    """Stop the page until someone has signed in on Home."""
    user = current_user()
    if user:
        return user
    from components.ui import inject_css
    inject_css()
    st.info("Sign in on Home to open this page.")
    if st.button("Back to Home", type="primary"):
        st.switch_page("views/home.py")
    st.stop()


def role_label(user: dict) -> str:
    return ROLE_LABELS.get(user.get("role"), user.get("role", ""))


def can_record(user: dict | None) -> bool:
    """Only a floor inspector saves a shelf count. A reviewer can read the log."""
    return bool(user) and user.get("role") == INSPECTOR
