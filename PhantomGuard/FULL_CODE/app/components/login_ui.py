"""PhantomGuard auth UI — sign-in, self-register + OTP, forgot-password (Phases 2–6)."""

from __future__ import annotations

import streamlit as st

from components.data import get_identity_store
from components.ui import logo_mark_html
from src.auth import ADMIN, ROLE_LABELS, STORE_MANAGER

_ROLE_OPTIONS = [
    (ADMIN, "Administrator"),
    (STORE_MANAGER, "Store Manager"),
]


def _login_shell_css() -> None:
    # Split-pane login: brand | form. Avoid flex-padding on every Streamlit child
    # (that previously stacked into multi-viewport scroll / overlap).
    st.markdown(
        """
<style>
@import url('https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@500;600;700;800&display=swap');

[data-testid="stSidebar"], [data-testid="stSidebarCollapsedControl"] {display:none !important;}
[data-testid="stHeader"] {background:transparent !important; height:0 !important;}
section.main > div {padding-top:0 !important;}
[data-testid="stAppViewContainer"] > .main,
[data-testid="stAppViewContainer"] {background:#E8EEF5 !important;}

.block-container {
  max-width:100% !important; width:100% !important;
  padding:0 !important; margin:0 !important;
}

div[class*="st-key-pg_login_card"] {
  background:transparent !important; border:none !important; border-radius:0 !important;
  box-shadow:none !important; padding:0 !important; margin:0 !important;
  width:100% !important; max-width:100% !important;
}
div[class*="st-key-pg_login_card"] > div[data-testid="stHorizontalBlock"] {
  align-items:stretch !important;
  gap:0 !important;
  min-height:100dvh !important;
  margin:0 !important;
  flex-wrap:nowrap !important;
}
div[class*="st-key-pg_login_card"] > div[data-testid="stHorizontalBlock"]
  > div[data-testid="column"],
div[class*="st-key-pg_login_card"] > div[data-testid="stHorizontalBlock"]
  > div[data-testid="stColumn"] {
  width:50% !important; flex:1 1 50% !important;
  min-width:0 !important; max-width:50% !important;
  padding:0 !important; margin:0 !important;
}

div[class*="st-key-pg_login_brand"] {
  background:
    radial-gradient(1200px 600px at 10% 0%, #DBEAFE88 0%, transparent 55%),
    linear-gradient(165deg,#F0F5FB 0%,#E4ECF6 55%,#DDE7F4 100%) !important;
  border:none !important; border-radius:0 !important; box-shadow:none !important;
  min-height:100dvh !important; height:100% !important;
  padding:clamp(1.5rem, 4vh, 2.75rem) clamp(1.5rem, 4vw, 3rem) !important;
  color:#0B1B33;
  display:flex !important; flex-direction:column !important;
  justify-content:center !important; align-items:flex-start !important;
  box-sizing:border-box !important;
  position:relative; z-index:1;
  overflow:auto !important;
}
div[class*="st-key-pg_login_brand"] [data-testid="stElementContainer"],
div[class*="st-key-pg_login_brand"] div[data-testid="element-container"],
div[class*="st-key-pg_login_brand"] .element-container {
  margin:0 !important; padding:0 !important;
}
.pg-login-brand-mark {
  max-width:28rem; width:100%;
  display:flex; flex-direction:column; align-items:flex-start;
  position:relative; z-index:2;
}
.pg-login-brand-mark .pg-logo {margin:0 0 4px 0;}
.pg-login-brand-mark .pg-logo img {width:48px; height:48px; display:block;}
.pg-login-title {
  font-family:"Plus Jakarta Sans",sans-serif !important; font-weight:800;
  font-size:clamp(1.6rem, 2.2vw, 2rem); letter-spacing:-0.03em; color:#0B1B33;
  margin:12px 0 0 0 !important; line-height:1.2;
}
.pg-login-tag {
  color:#475569; font-size:1.02rem; line-height:1.55;
  margin:14px 0 0 0 !important; max-width:34ch;
}
.pg-login-foot {
  color:#64748B; font-size:0.82rem; line-height:1.5;
  margin:18px 0 0 0 !important; max-width:38ch;
  padding-top:14px; border-top:1px solid #CBD5E1;
}

div[class*="st-key-pg_login_form"] {
  background:#fff !important; border:none !important; border-radius:0 !important;
  box-shadow:none !important;
  min-height:100dvh !important; height:100% !important;
  padding:clamp(1.25rem, 3vh, 2rem) clamp(1.25rem, 3.5vw, 2.5rem) !important;
  box-sizing:border-box !important;
  overflow-y:auto !important;
  position:relative; z-index:2;
  display:flex !important; flex-direction:column !important;
  justify-content:center !important;
}
/* Only the top-level form stack — do not nest-center every vertical block */
div[class*="st-key-pg_login_form"] > div[data-testid="stVerticalBlock"] {
  max-width:24rem !important;
  width:100% !important;
  margin-left:auto !important;
  margin-right:auto !important;
  gap:0.4rem !important;
}
div[class*="st-key-pg_login_form"] [data-testid="stElementContainer"],
div[class*="st-key-pg_login_form"] div[data-testid="element-container"],
div[class*="st-key-pg_login_form"] .element-container {
  margin-top:0 !important;
  margin-bottom:0.2rem !important;
}
div[class*="st-key-pg_login_form"] .stButton > button {
  border-radius:12px !important; font-weight:700 !important; min-height:2.55rem;
  width:100% !important;
}
div[class*="st-key-pg_login_form"] hr {
  margin:0.65rem 0 !important; border:none; border-top:1px solid #E2E8F0;
}
div[class*="st-key-pg_login_form"] .stRadio [role="radiogroup"] {gap:0.5rem !important;}

.pg-login-h {
  font-family:"Plus Jakarta Sans",sans-serif !important; font-weight:800;
  font-size:1.35rem; letter-spacing:-0.02em; color:#0B1B33; margin:0 0 4px 0;
}
.pg-login-eyebrow {
  font-size:0.72rem; font-weight:700; letter-spacing:0.08em; text-transform:uppercase;
  color:#2563EB; margin:0.35rem 0 6px 0;
}
.pg-login-sub {
  color:#64748B; font-size:0.9rem; line-height:1.4; margin:0 0 0.65rem 0;
}

@media (min-width:961px) {
  .block-container {height:100dvh !important; overflow:hidden !important;}
}
@media (max-width:960px) {
  [data-testid="stAppViewContainer"] {overflow:auto !important;}
  .block-container {height:auto !important; overflow:visible !important;}
  div[class*="st-key-pg_login_card"] > div[data-testid="stHorizontalBlock"] {
    flex-direction:column !important; flex-wrap:wrap !important; min-height:0 !important;
  }
  div[class*="st-key-pg_login_card"] > div[data-testid="stHorizontalBlock"]
    > div[data-testid="column"],
  div[class*="st-key-pg_login_card"] > div[data-testid="stHorizontalBlock"]
    > div[data-testid="stColumn"] {
    width:100% !important; max-width:100% !important; flex:1 1 auto !important;
  }
  div[class*="st-key-pg_login_brand"] {
    min-height:auto !important; height:auto !important;
    padding:1.35rem 1.25rem !important;
    justify-content:flex-start !important;
  }
  div[class*="st-key-pg_login_form"] {
    min-height:auto !important; height:auto !important;
    padding:1.25rem 1.15rem 2rem !important;
    justify-content:flex-start !important;
    overflow:visible !important;
  }
  div[class*="st-key-pg_login_form"] > div[data-testid="stVerticalBlock"] {
    max-width:28rem !important;
  }
}
</style>
        """,
        unsafe_allow_html=True,
    )


def _clear_auth_flow_keys() -> None:
    for k in (
        "pg_auth_view",
        "pg_otp_step",
        "pg_otp_email",
        "pg_otp_role",
        "pg_login_otp",
        "pg_reg_email",
        "pg_reg_role",
        "pg_reg_name",
        "pg_reset_email",
        "pg_reset_role",
        "pg_reset_token",
        "pg_login_mode",
    ):
        st.session_state.pop(k, None)


def _complete_login(user: dict) -> None:
    st.session_state["pg_session_id"] = user["session_id"]
    st.session_state["pg_user"] = {
        "id": user["id"],
        "email": user["email"],
        "display_name": user["display_name"],
        "role": user["role"],
    }
    _clear_auth_flow_keys()
    st.rerun()


def _set_view(view: str) -> None:
    st.session_state["pg_auth_view"] = view
    st.rerun()


def _brand_copy(view: str) -> tuple[str, str]:
    if view == "register":
        return (
            "Create an account as Store Manager — or the first Administrator. "
            "We email a code before the account is created.",
            "Self-register verifies your email. An admin assigns store access afterward.",
        )
    if view in ("verify_register",):
        return (
            "Enter the 6-digit code from your inbox to finish creating your account.",
            "Codes expire in 5 minutes. Check Spam if you do not see the email.",
        )
    if view in ("forgot", "verify_reset", "new_password"):
        return (
            "Reset your password with a one-time code sent to your work email.",
            "After reset, sign in with email and the new password.",
        )
    return (
        "Monitor phantom stock-outs, inspection queues, and store risk from one secure workspace.",
        "Password sign-in for all roles. Optional email code for any existing account (role must match).",
    )


def render_login(*, bootstrap_hint: str | None = None) -> None:
    # Login CSS only — skip dashboard inject_css (it fights the split-pane layout).
    _login_shell_css()
    view = st.session_state.get("pg_auth_view") or "sign_in"
    tag, foot = _brand_copy(view)

    with st.container(key="pg_login_card"):
        left, right = st.columns(2, gap=None)
        with left, st.container(key="pg_login_brand"):
            st.markdown(
                f'<div class="pg-login-brand-mark"><div class="pg-logo">{logo_mark_html()}</div>'
                f'<div class="pg-login-title">PhantomGuard</div>'
                f'<div class="pg-login-tag">{tag}</div>'
                f'<div class="pg-login-foot">{foot}</div></div>',
                unsafe_allow_html=True,
            )
        with right, st.container(key="pg_login_form"):
            if view == "register":
                _render_register()
            elif view == "verify_register":
                _render_verify_register()
            elif view == "forgot":
                _render_forgot()
            elif view == "verify_reset":
                _render_verify_reset()
            elif view == "new_password":
                _render_new_password()
            else:
                _render_sign_in(bootstrap_hint=bootstrap_hint)


def _role_select(key: str, *, label: str = "Role") -> str:
    role_codes = [c for c, _ in _ROLE_OPTIONS]
    role_labels = {c: lab for c, lab in _ROLE_OPTIONS}
    return st.selectbox(
        label,
        role_codes,
        format_func=lambda c: role_labels.get(c, c),
        key=key,
        help="Must match the role for this email.",
    )


def _render_sign_in(*, bootstrap_hint: str | None = None) -> None:
    if st.button("← Back to home", key="pg_login_back_home"):
        st.session_state["pg_show_login"] = False
        _clear_auth_flow_keys()
        st.rerun()
    st.markdown(
        '<div class="pg-login-eyebrow">Welcome back</div>'
        '<div class="pg-login-h">Sign in</div>'
        '<p class="pg-login-sub">Use your work email and password. Optional email code for any existing account.</p>',
        unsafe_allow_html=True,
    )

    if bootstrap_hint == "EMPTY_NEED_PROVISION":
        st.info(
            "No users yet. **Create account** as Administrator (first admin only), "
            "or run `scripts/provision_admin.py`. Configure mail in `.env` first."
        )
    elif bootstrap_hint:
        st.error(f"Could not bootstrap admin: {bootstrap_hint}")

    mode = st.radio(
        "Sign-in method",
        ["Password", "Code"],
        horizontal=True,
        key="pg_login_mode",
        help="Password is default for all roles. Code sends a 6-digit OTP (existing accounts).",
    )
    role = _role_select("pg_login_role", label="Sign in as")

    if mode == "Password":
        # st.form keeps email/password bound on submit (avoids empty-password races with buttons).
        with st.form("pg_password_login_form", clear_on_submit=False):
            email = st.text_input(
                "Email address",
                placeholder="you@company.com",
                autocomplete="username",
                key="pg_login_email",
            )
            password = st.text_input(
                "Password",
                type="password",
                autocomplete="current-password",
                key="pg_login_password",
            )
            submitted = st.form_submit_button("Continue", type="primary", width="stretch")
        if submitted:
            store = get_identity_store()
            result = store.attempt_password_login(email, password, role_intent=role)
            if not result.get("ok"):
                st.error(result.get("message") or "Sign-in failed.")
            else:
                _complete_login(result["user"])
        if st.button("Forgot password?", key="pg_goto_forgot"):
            st.session_state["pg_reset_email"] = (
                st.session_state.get("pg_login_email") or ""
            ).strip().lower()
            st.session_state["pg_reset_role"] = role
            _set_view("forgot")
    else:
        email = st.text_input(
            "Email address",
            placeholder="you@company.com",
            autocomplete="username",
            key="pg_login_email_otp",
        )
        step = st.session_state.get("pg_otp_step", "email")
        if step == "email":
            if st.button("Send verification code", type="primary", width="stretch", key="pg_send_login_otp"):
                store = get_identity_store()
                res = store.request_email_otp(email, role_intent=role)
                if res.get("ok"):
                    st.session_state["pg_otp_step"] = "code"
                    st.session_state["pg_otp_email"] = (email or "").strip().lower()
                    st.session_state["pg_otp_role"] = role
                    st.success(res.get("message") or "Check your inbox.")
                    st.rerun()
                else:
                    st.error(res.get("message") or "Could not send code.")
        else:
            st.caption(
                f"Code sent to `{st.session_state.get('pg_otp_email', email)}` · "
                f"{ROLE_LABELS.get(st.session_state.get('pg_otp_role', role), role)}"
            )
            code = st.text_input(
                "Verification code",
                placeholder="6-digit code",
                max_chars=8,
                autocomplete="one-time-code",
                key="pg_login_otp",
            )
            c1, c2 = st.columns(2)
            if c1.button("Verify & sign in", type="primary", width="stretch"):
                store = get_identity_store()
                user = store.verify_email_otp(
                    st.session_state.get("pg_otp_email") or email,
                    code,
                    role_intent=st.session_state.get("pg_otp_role") or role,
                )
                if not user:
                    st.error("Invalid or expired code, or role mismatch.")
                else:
                    _complete_login(user)
            if c2.button("Different email", width="stretch"):
                st.session_state["pg_otp_step"] = "email"
                st.rerun()
            if st.button("Resend code", key="pg_otp_resend"):
                store = get_identity_store()
                res = store.request_email_otp(
                    st.session_state.get("pg_otp_email") or email,
                    role_intent=st.session_state.get("pg_otp_role") or role,
                )
                if res.get("ok"):
                    st.info(res.get("message") or "Code resent.")
                else:
                    st.error(res.get("message") or "Could not resend.")

    st.divider()
    st.caption("Need an account?")
    if st.button("Create account", width="stretch", key="pg_goto_register"):
        _set_view("register")


def _render_register() -> None:
    st.markdown(
        '<div class="pg-login-eyebrow">Get started</div>'
        '<div class="pg-login-h">Create your account</div>'
        '<p class="pg-login-sub">Choose a role, then verify your email. '
        "Administrator self-register is only allowed when no admin exists yet.</p>",
        unsafe_allow_html=True,
    )
    role = _role_select("pg_reg_role_sel", label="Register as")
    name = st.text_input("Display name", placeholder="Your name", key="pg_reg_name_in")
    email = st.text_input("Email address", placeholder="you@company.com", key="pg_reg_email_in")
    password = st.text_input(
        "Password",
        type="password",
        placeholder="At least 8 characters",
        key="pg_reg_password_in",
    )
    if st.button("Continue", type="primary", width="stretch", key="pg_reg_continue"):
        store = get_identity_store()
        res = store.start_registration(
            email=email,
            password=password,
            display_name=name,
            role=role,
        )
        if res.get("ok"):
            st.session_state["pg_reg_email"] = (email or "").strip().lower()
            st.session_state["pg_reg_role"] = role
            st.session_state["pg_reg_name"] = (name or "").strip()
            st.success(res.get("message") or "Code sent.")
            _set_view("verify_register")
        else:
            st.error(res.get("message") or "Could not start registration.")
    if st.button("Already have an account? Sign in", key="pg_reg_to_signin"):
        _set_view("sign_in")
    if st.button("← Back to home", key="pg_reg_home"):
        st.session_state["pg_show_login"] = False
        _clear_auth_flow_keys()
        st.rerun()


def _render_verify_register() -> None:
    email = st.session_state.get("pg_reg_email") or ""
    st.markdown(
        '<div class="pg-login-eyebrow">Check your inbox</div>'
        '<div class="pg-login-h">Verify your email</div>'
        f'<p class="pg-login-sub">Enter the 6-digit code sent to <strong>{email}</strong>. '
        "Check Inbox and Spam.</p>",
        unsafe_allow_html=True,
    )
    if email:
        st.info(f"We sent a verification code to {email}.")
    code = st.text_input(
        "Verification code",
        placeholder="6-digit code",
        max_chars=8,
        key="pg_reg_otp",
    )
    if st.button("Verify email", type="primary", width="stretch", key="pg_reg_verify"):
        store = get_identity_store()
        res = store.verify_registration(email, code)
        if res.get("ok"):
            st.success(res.get("message") or "Account created.")
            _clear_auth_flow_keys()
            st.session_state["pg_auth_view"] = "sign_in"
            st.rerun()
        else:
            st.error(res.get("message") or "Verification failed.")
    if st.button("Resend code", key="pg_reg_resend"):
        store = get_identity_store()
        res = store.resend_registration_otp(email)
        if res.get("ok"):
            st.info(res.get("message") or "Code resent.")
        else:
            st.error(res.get("message") or "Could not resend.")
    if st.button("Back to account details", key="pg_reg_back_details"):
        _set_view("register")
    if st.button("Already have an account? Sign in", key="pg_reg_verify_signin"):
        _set_view("sign_in")


def _render_forgot() -> None:
    st.markdown(
        '<div class="pg-login-eyebrow">Account recovery</div>'
        '<div class="pg-login-h">Forgot password</div>'
        '<p class="pg-login-sub">We email a code to your registered address.</p>',
        unsafe_allow_html=True,
    )
    role = _role_select("pg_forgot_role", label="Account role")
    email = st.text_input(
        "Email address",
        value=st.session_state.get("pg_reset_email") or "",
        key="pg_forgot_email",
    )
    if st.button("Send reset code", type="primary", width="stretch", key="pg_forgot_send"):
        store = get_identity_store()
        res = store.start_password_reset(email=email, role_intent=role)
        if res.get("ok"):
            st.session_state["pg_reset_email"] = (email or "").strip().lower()
            st.session_state["pg_reset_role"] = role
            st.success(res.get("message") or "Code sent.")
            _set_view("verify_reset")
        else:
            st.error(res.get("message") or "Could not send reset code.")
    if st.button("← Back to sign in", key="pg_forgot_back"):
        _set_view("sign_in")


def _render_verify_reset() -> None:
    email = st.session_state.get("pg_reset_email") or ""
    role = st.session_state.get("pg_reset_role") or STORE_MANAGER
    st.markdown(
        '<div class="pg-login-eyebrow">Check your inbox</div>'
        '<div class="pg-login-h">Enter reset code</div>'
        f'<p class="pg-login-sub">Code sent to <strong>{email}</strong>.</p>',
        unsafe_allow_html=True,
    )
    code = st.text_input("Verification code", placeholder="6-digit code", key="pg_reset_otp")
    if st.button("Verify code", type="primary", width="stretch", key="pg_reset_verify"):
        store = get_identity_store()
        res = store.verify_password_reset(email, code, role_intent=role)
        if res.get("ok") and res.get("reset_token"):
            st.session_state["pg_reset_token"] = res["reset_token"]
            st.success(res.get("message") or "Verified.")
            _set_view("new_password")
        else:
            st.error(res.get("message") or "Invalid code.")
    if st.button("Resend code", key="pg_reset_resend"):
        store = get_identity_store()
        res = store.start_password_reset(email=email, role_intent=role)
        if res.get("ok"):
            st.info(res.get("message") or "Code resent.")
        else:
            st.error(res.get("message") or "Could not resend.")
    if st.button("← Back", key="pg_reset_back"):
        _set_view("forgot")


def _render_new_password() -> None:
    email = st.session_state.get("pg_reset_email") or ""
    token = st.session_state.get("pg_reset_token") or ""
    st.markdown(
        '<div class="pg-login-eyebrow">Almost done</div>'
        '<div class="pg-login-h">Choose a new password</div>'
        f'<p class="pg-login-sub">For <strong>{email}</strong> · at least 8 characters.</p>',
        unsafe_allow_html=True,
    )
    p1 = st.text_input("New password", type="password", key="pg_new_pw1")
    p2 = st.text_input("Confirm password", type="password", key="pg_new_pw2")
    if st.button("Update password", type="primary", width="stretch", key="pg_new_pw_save"):
        if p1 != p2:
            st.error("Passwords do not match.")
        else:
            store = get_identity_store()
            res = store.complete_password_reset(email=email, reset_token=token, new_password=p1)
            if res.get("ok"):
                st.success(res.get("message") or "Password updated.")
                _clear_auth_flow_keys()
                st.session_state["pg_auth_view"] = "sign_in"
                st.rerun()
            else:
                st.error(res.get("message") or "Could not update password.")
    if st.button("← Back to sign in", key="pg_new_pw_signin"):
        _set_view("sign_in")
