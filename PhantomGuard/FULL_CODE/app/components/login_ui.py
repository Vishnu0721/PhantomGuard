"""PhantomGuard sign-in — Admin: email OTP; Store Manager / LP: password (pilot until OTP)."""
from __future__ import annotations

import streamlit as st

from components.data import get_identity_store
from components.ui import inject_css, logo_mark_html
from src.auth import ADMIN, FLOOR_PASSWORD_ROLES, LP_MANAGER, ROLE_LABELS, STORE_MANAGER


_ROLE_OPTIONS = [
    (ADMIN, "Administrator"),
    (STORE_MANAGER, "Store Manager"),
    (LP_MANAGER, "Loss Prevention Manager"),
]


def _login_shell_css() -> None:
    st.markdown(
        """
<style>
[data-testid="stSidebar"], [data-testid="stSidebarCollapsedControl"] {display:none !important;}
[data-testid="stHeader"] {background:transparent;}
[data-testid="stAppViewContainer"] > .main,
[data-testid="stAppViewContainer"] {background:#E8EEF5 !important;}
.block-container {
  max-width:960px !important; padding-top:clamp(1.5rem,6vh,4rem) !important;
  padding-bottom:2rem !important;
}
div[class*="st-key-pg_login_card"] {
  background:#fff; border:1px solid #E2E8F0; border-radius:20px;
  box-shadow:0 16px 48px #0b183014; overflow:hidden; padding:0 !important;
}
div[class*="st-key-pg_login_brand"] {
  background:linear-gradient(165deg,#0B1B33 0%,#132844 58%,#0B1B33 100%) !important;
  border:none !important; border-radius:0 !important; box-shadow:none !important;
  min-height:520px; padding:44px 36px !important; color:#E8EEF7;
}
div[class*="st-key-pg_login_form"] {
  background:#fff !important; border:none !important; border-radius:0 !important;
  box-shadow:none !important; min-height:520px; padding:40px 36px 28px !important;
}
.pg-login-brand-mark .pg-logo img {width:48px; height:48px;}
.pg-login-title {
  font-family:"Plus Jakarta Sans","Inter",sans-serif !important; font-weight:800;
  font-size:1.55rem; letter-spacing:-0.03em; color:#fff; margin:16px 0 0 0;
}
.pg-login-tag {color:#94A3B8; font-size:0.95rem; line-height:1.5; margin-top:10px; max-width:28ch;}
.pg-login-foot {color:#64748B; font-size:0.75rem; line-height:1.45; margin-top:2.5rem;}
.pg-login-h {
  font-family:"Plus Jakarta Sans","Inter",sans-serif !important; font-weight:800;
  font-size:1.35rem; letter-spacing:-0.02em; color:#0B1B33; margin:0 0 4px 0;
}
.pg-login-sub {color:#64748B; font-size:0.88rem; margin:0 0 1.25rem 0;}
@media (max-width:800px) {
  div[class*="st-key-pg_login_brand"], div[class*="st-key-pg_login_form"] {min-height:0;}
  div[class*="st-key-pg_login_brand"] {padding:28px 22px !important;}
  div[class*="st-key-pg_login_form"] {padding:24px 20px !important;}
}
</style>
        """,
        unsafe_allow_html=True,
    )


def _complete_login(user: dict) -> None:
    st.session_state["pg_session_id"] = user["session_id"]
    st.session_state["pg_user"] = {
        "id": user["id"],
        "email": user["email"],
        "display_name": user["display_name"],
        "role": user["role"],
    }
    for k in ("pg_otp_step", "pg_otp_email", "pg_otp_role", "pg_login_otp"):
        st.session_state.pop(k, None)
    st.rerun()


def render_login(*, bootstrap_hint: str | None = None) -> None:
    inject_css()
    _login_shell_css()

    with st.container(key="pg_login_card"):
        left, right = st.columns([1.05, 1], gap="small")
        with left, st.container(key="pg_login_brand"):
            st.markdown(
                f'<div class="pg-login-brand-mark"><div class="pg-logo">{logo_mark_html()}</div>'
                f'<div class="pg-login-title">PhantomGuard</div>'
                f'<div class="pg-login-tag">Smarter stores. Fewer phantom stock-outs. '
                f'Admin uses email OTP; floor roles use a temporary password until OTP is enabled.</div>'
                f'<div class="pg-login-foot">The role menu must match your assigned account. '
                f'Permissions always come from administrator assignment.</div></div>',
                unsafe_allow_html=True,
            )
        with right, st.container(key="pg_login_form"):
            st.markdown(
                '<div class="pg-login-h">Sign in</div>'
                '<p class="pg-login-sub">Select your role, then email + code (Admin) or password (Store / LP).</p>',
                unsafe_allow_html=True,
            )

            if st.button("← Back to home", key="pg_login_back_home"):
                st.session_state["pg_show_login"] = False
                st.session_state.pop("pg_otp_step", None)
                st.rerun()

            if bootstrap_hint == "EMPTY_NEED_PROVISION":
                st.warning(
                    "No users yet. Provision the first administrator with a **real work email**, "
                    "configure mail in `.env`, then restart Streamlit.\n\n"
                    "`py -3.11 scripts/provision_admin.py --email your.name@gmail.com`"
                )
            elif bootstrap_hint:
                st.error(f"Could not bootstrap admin: {bootstrap_hint}")

            step = st.session_state.get("pg_otp_step", "email")
            role_codes = [c for c, _ in _ROLE_OPTIONS]
            role_labels = {c: lab for c, lab in _ROLE_OPTIONS}

            role = st.selectbox(
                "Sign in as",
                role_codes,
                format_func=lambda c: role_labels.get(c, c),
                key="pg_login_role",
                help="Must match the role assigned to your email.",
            )
            email = st.text_input(
                "Work email",
                placeholder="you@company.com",
                autocomplete="username",
                key="pg_login_email",
            )

            # ---- Floor roles: password pilot (OTP later) ----
            if role in FLOOR_PASSWORD_ROLES:
                password = st.text_input(
                    "Password",
                    type="password",
                    autocomplete="current-password",
                    key="pg_login_password",
                )
                if st.button("Sign in", type="primary", width="stretch", key="pg_login_password_btn"):
                    store = get_identity_store()
                    user = store.authenticate(email, password, role_intent=role)
                    if not user:
                        st.error(
                            "Sign-in failed. Check email, password, and that the selected role "
                            "matches this account."
                        )
                    else:
                        _complete_login(user)
                st.caption(
                    "Temporary password login for Store Manager / Loss Prevention. "
                    "OTP will replace this later. Admin still uses email verification."
                )
                return

            # ---- Administrator: email OTP ----
            if step == "email":
                if st.button("Send verification code", type="primary", width="stretch"):
                    store = get_identity_store()
                    res = store.request_email_otp(email, role_intent=role)
                    if res.get("ok"):
                        st.session_state["pg_otp_step"] = "code"
                        st.session_state["pg_otp_email"] = (email or "").strip().lower()
                        st.session_state["pg_otp_role"] = role
                        st.success(res.get("message") or "Check your inbox for a verification code.")
                        st.rerun()
                    else:
                        st.error(res.get("message") or "Could not send a verification code.")
            else:
                st.caption(
                    f"Code sent · **{ROLE_LABELS.get(st.session_state.get('pg_otp_role', role), role)}** · "
                    f"`{st.session_state.get('pg_otp_email', email)}`"
                )
                code = st.text_input(
                    "Verification code",
                    placeholder="6-digit code",
                    max_chars=8,
                    autocomplete="one-time-code",
                    key="pg_login_otp",
                )
                v1, v2 = st.columns(2)
                verify = v1.button("Verify & sign in", type="primary", width="stretch")
                back = v2.button("Different email", width="stretch")
                if back:
                    st.session_state["pg_otp_step"] = "email"
                    st.session_state.pop("pg_otp_email", None)
                    st.rerun()
                if verify:
                    store = get_identity_store()
                    user = store.verify_email_otp(
                        st.session_state.get("pg_otp_email") or email,
                        code,
                        role_intent=st.session_state.get("pg_otp_role") or role,
                    )
                    if not user:
                        st.error(
                            "Invalid or expired code, or the selected role does not match "
                            "this account."
                        )
                    else:
                        _complete_login(user)
                if st.button("Resend code", key="pg_otp_resend"):
                    store = get_identity_store()
                    res = store.request_email_otp(
                        st.session_state.get("pg_otp_email") or email,
                        role_intent=st.session_state.get("pg_otp_role") or role,
                    )
                    if res.get("ok"):
                        st.info(res.get("message") or "A new code was sent if the account exists.")
                    else:
                        st.error(res.get("message") or "Could not resend.")

            st.caption("Admin OTP codes expire in 5 minutes. Never share your code.")
