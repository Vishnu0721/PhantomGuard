"""Email OTP delivery for PhantomGuard sign-in.

Paths (first match wins):
  C) Noteify HTTPS POST (`PHANTOMGUARD_NOTEIFY_API_KEY`) — https://noteify.org/email/
  B) Resend HTTPS API (`PHANTOMGUARD_RESEND_API_KEY`)
  A) SMTP STARTTLS (Gmail App Password + 2SV)

Never log the plaintext code. Credentials come from env / `.env` only.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import secrets
import smtplib
import ssl
import urllib.error
import urllib.request
from email.message import EmailMessage
from typing import Any

log = logging.getLogger(__name__)

OTP_LENGTH = 6
OTP_TTL_SECONDS = 5 * 60
OTP_MAX_ATTEMPTS = 5
OTP_SEND_MAX_PER_WINDOW = 3
OTP_SEND_WINDOW_SECONDS = 10 * 60
OTP_RESEND_COOLDOWN_SECONDS = 60

_PLACEHOLDER_PASSWORDS = {
    "",
    "your-app-password",
    "changeme",
    "password",
    "secret",
    "xxxx",
}


def generate_otp(length: int = OTP_LENGTH) -> str:
    upper = 10**length
    return f"{secrets.randbelow(upper):0{length}d}"


def hash_otp(code: str, *, salt: str) -> str:
    material = f"{salt}:{code}".encode()
    return hashlib.sha256(material).hexdigest()


def otp_matches(code: str, *, salt: str, digest: str) -> bool:
    expected = hash_otp(code, salt=salt)
    return hmac.compare_digest(expected, digest)


def _merged_env(override: dict[str, str] | None = None) -> dict[str, str]:
    """Merge process env with FULL_CODE/.env.

    For local OTP setup, non-empty `.env` values win over leftover PowerShell
    `$env:PHANTOMGUARD_*` placeholders from earlier sessions.
    Explicit `override=` (tests) still wins last.
    """
    merged: dict[str, str] = {k: str(v) for k, v in os.environ.items() if v is not None}
    try:
        from src.config import _read_dotenv

        for key, val in _read_dotenv().items():
            if not key.startswith("PHANTOMGUARD_"):
                # Keep standard dotenv behaviour for unrelated keys.
                merged.setdefault(key, val)
                continue
            if val.strip():
                merged[key] = val
    except Exception as exc:
        log.debug("dotenv merge skipped: %s", exc)
    if override is not None:
        merged.update(override)
    return merged


def smtp_settings_from_env(env: dict[str, str] | None = None) -> dict[str, Any]:
    e = _merged_env(env)
    host = (e.get("PHANTOMGUARD_SMTP_HOST") or "").strip()
    port = int(e.get("PHANTOMGUARD_SMTP_PORT") or "587")
    user = (e.get("PHANTOMGUARD_SMTP_USER") or "").strip()
    # Gmail app passwords are often copied with spaces — strip them.
    password = (e.get("PHANTOMGUARD_SMTP_PASSWORD") or "").replace(" ", "").strip()
    sender = (e.get("PHANTOMGUARD_SMTP_FROM") or user or "").strip()
    use_tls = (e.get("PHANTOMGUARD_SMTP_TLS") or "1").strip().lower() not in ("0", "false", "no")
    resend_key = (e.get("PHANTOMGUARD_RESEND_API_KEY") or "").strip()
    noteify_key = (e.get("PHANTOMGUARD_NOTEIFY_API_KEY") or "").strip()
    noteify_url = (e.get("PHANTOMGUARD_NOTEIFY_URL") or "https://noteify.org/email/").strip()
    placeholder_users = {
        "you@company.com",
        "noreply@company.com",
        "your.real.address@gmail.com",
        "your.real.address@example.com",
    }
    placeholder = (
        password.lower() in _PLACEHOLDER_PASSWORDS
        or password.lower().replace("x", "") == ""  # all x's from the example
        or user.lower() in placeholder_users
        or sender.lower() in placeholder_users
    )
    gmail_host = "gmail.com" in host.lower() or "google.com" in host.lower()
    # Gmail App Passwords are 16 letters (spaces optional). Normal passwords must not look "ready".
    gmail_app_password_ok = (not gmail_host) or (len(password) == 16 and password.isalpha())
    smtp_ready = bool(host and sender and user and password and not placeholder and gmail_app_password_ok)
    return {
        "configured": bool(smtp_ready or resend_key or noteify_key),
        "smtp_ready": smtp_ready,
        "host": host,
        "port": port,
        "user": user,
        "password": password,
        "sender": sender or (e.get("PHANTOMGUARD_RESEND_FROM") or "").strip(),
        "use_tls": use_tls,
        "resend_api_key": resend_key,
        "noteify_api_key": noteify_key,
        "noteify_url": noteify_url or "https://noteify.org/email/",
        "placeholder_detected": bool(placeholder and host),
        "needs_gmail_app_password": bool(gmail_host and password and not gmail_app_password_ok),
    }


def _otp_email_copy(*, code: str, role_label: str, purpose: str) -> tuple[str, str]:
    """Return (subject, plaintext) for SMTP/Resend. Noteify uses HTML separately."""
    mins = OTP_TTL_SECONDS // 60
    if purpose == "register":
        # Fixed register subject (UniSup pattern; PhantomGuard product name).
        return (
            "Verify your PhantomGuard registration",
            (
                f"Your PhantomGuard registration code is: {code}\n\n"
                f"Role: {role_label}\n"
                f"Enter this code to finish creating your account. Expires in {mins} minutes.\n"
                "If you did not start registration, ignore this email.\n"
            ),
        )
    if purpose == "reset":
        return (
            "Reset your PhantomGuard password",
            (
                f"Your PhantomGuard password-reset code is: {code}\n\n"
                f"Role context: {role_label}\n"
                f"Expires in {mins} minutes.\n"
                "If you did not request a reset, ignore this email.\n"
            ),
        )
    return (
        "PhantomGuard sign-in code",
        (
            f"Your PhantomGuard verification code is: {code}\n\n"
            f"Role context: {role_label}\n"
            f"This code expires in {mins} minutes.\n"
            "If you did not request this, ignore the email.\n"
        ),
    )


def _html_escape(s: str) -> str:
    return (s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def _otp_html_body(
    *,
    code: str,
    role_label: str,
    purpose: str,
    display_name: str = "",
) -> str:
    """Noteify HTML body. Name is interpolated only into HTML — never sent as a JSON field."""
    mins = OTP_TTL_SECONDS // 60
    hello = _html_escape((display_name or "").strip() or "there")
    code_h = _html_escape(code)
    role_h = _html_escape(role_label)
    if purpose == "register":
        intro = f"Hello {hello},<br><br>Use this code to verify your PhantomGuard registration:"
    elif purpose == "reset":
        intro = f"Hello {hello},<br><br>Use this code to reset your PhantomGuard password:"
    else:
        intro = f"Hello {hello},<br><br>Your PhantomGuard sign-in verification code:"
    return (
        '<html><body style="font-family:Arial,sans-serif;line-height:1.5;color:#0B1B33">'
        f"<p>{intro}</p>"
        f'<p style="font-size:28px;font-weight:700;letter-spacing:0.12em">{code_h}</p>'
        f"<p>Role context: {role_h}<br>Expires in {mins} minutes.</p>"
        '<p style="color:#64748B;font-size:12px">This message was sent by PhantomGuard.</p>'
        "</body></html>"
    )


def _send_via_noteify(
    *,
    to_email: str,
    code: str,
    role_label: str,
    settings: dict[str, Any],
    purpose: str = "login",
    display_name: str = "",
) -> None:
    """POST Noteify with live JSON only: apikey, email, subject, body (no type/name/from/app id)."""
    api_key = settings.get("noteify_api_key") or ""
    url = (settings.get("noteify_url") or "https://noteify.org/email/").strip()
    if not api_key:
        raise RuntimeError("Noteify is not configured. Set PHANTOMGUARD_NOTEIFY_API_KEY in FULL_CODE/.env.")
    subject, _ = _otp_email_copy(code=code, role_label=role_label, purpose=purpose)
    # Recipient must be normalized lowercase (caller already lowercases; enforce here).
    recipient = (to_email or "").strip().lower()
    payload = {
        "apikey": api_key,
        "email": recipient,
        "subject": subject,
        "body": _otp_html_body(
            code=code,
            role_label=role_label,
            purpose=purpose,
            display_name=display_name,
        ),
    }
    # Live Noteify contract: exactly these four fields — nothing else.
    if set(payload.keys()) != {"apikey", "email", "subject", "body"}:
        raise RuntimeError("Internal error: Noteify payload must be only apikey/email/subject/body.")
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "User-Agent": "PhantomGuard/1.0 (+noteify-otp)",
            "Accept": "application/json, text/plain, */*",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            if resp.status >= 300:
                raise RuntimeError(f"Noteify returned HTTP {resp.status}")
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", errors="replace")[:300]
        raise RuntimeError(f"Noteify rejected the send ({exc.code}): {err_body}") from exc
    except OSError as exc:
        raise RuntimeError(f"Could not reach Noteify: {exc}") from exc


def _send_via_resend(
    *,
    to_email: str,
    code: str,
    role_label: str,
    settings: dict[str, Any],
    purpose: str = "login",
) -> None:
    api_key = settings.get("resend_api_key") or ""
    sender = settings.get("sender") or ""
    if not api_key or not sender:
        raise RuntimeError(
            "Resend is not fully configured. Set PHANTOMGUARD_RESEND_API_KEY and "
            "PHANTOMGUARD_SMTP_FROM (or PHANTOMGUARD_RESEND_FROM)."
        )
    subject, body = _otp_email_copy(code=code, role_label=role_label, purpose=purpose)
    payload = {
        "from": sender,
        "to": [to_email],
        "subject": subject,
        "text": body,
    }
    req = urllib.request.Request(
        "https://api.resend.com/emails",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            # Resend/CDN returns 403 error 1010 when User-Agent is missing.
            "User-Agent": "PhantomGuard/1.0 (+local-otp)",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            if resp.status >= 300:
                raise RuntimeError(f"Resend returned HTTP {resp.status}")
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")[:300]
        raise RuntimeError(f"Resend rejected the send ({exc.code}): {body}") from exc
    except OSError as exc:
        raise RuntimeError(f"Could not reach Resend: {exc}") from exc


def _gmail_app_password_required(settings: dict[str, Any]) -> str | None:
    """Return a blocking error if Gmail is configured without a 16-char App Password."""
    host = (settings.get("host") or "").lower()
    if "gmail.com" not in host and "google.com" not in host:
        return None
    pwd = (settings.get("password") or "").replace(" ", "")
    # Google App Passwords are 16 alphabetic characters (often shown as 4x4 groups).
    if len(pwd) == 16 and pwd.isalpha():
        return None
    return (
        "Gmail SMTP will not accept your normal account password "
        f"(current password length={len(pwd)}). "
        "Google disabled 'less secure apps'; that is why you see "
        "'Connection unexpectedly closed' instead of a successful send.\n\n"
        "Fix:\n"
        "1) Enable 2-Step Verification on the Google account\n"
        "2) Create an App Password: https://myaccount.google.com/apppasswords\n"
        "3) Set PHANTOMGUARD_SMTP_PASSWORD in FULL_CODE/.env to that 16-character code\n"
        "4) Save .env, then re-run: py -3.11 scripts/test_email_otp.py --to your@gmail.com"
    )


def _smtp_send_message(msg: EmailMessage, settings: dict[str, Any]) -> None:
    """Send using port 587+STARTTLS, then fall back to 465 SSL (Gmail supports both)."""
    context = ssl.create_default_context()
    host = settings["host"]
    user = settings["user"]
    password = settings["password"]
    port = int(settings.get("port") or 587)
    errors: list[str] = []

    # Preferred: submission port 587 with STARTTLS
    try:
        with smtplib.SMTP(host, port, timeout=30) as server:
            server.ehlo()
            if settings.get("use_tls", True) and port != 465:
                server.starttls(context=context)
                server.ehlo()
            server.login(user, password)
            server.send_message(msg)
            return
    except smtplib.SMTPAuthenticationError as exc:
        raise RuntimeError(
            "SMTP login failed (535 Username/Password not accepted). "
            "Use a Gmail App Password, not your normal Gmail password. "
            "https://myaccount.google.com/apppasswords"
        ) from exc
    except (smtplib.SMTPException, OSError) as exc:
        errors.append(f"port {port}: {exc}")

    # Fallback: implicit TLS on 465 (common when 587 is flaky on some networks)
    if port != 465:
        try:
            with smtplib.SMTP_SSL(host, 465, context=context, timeout=30) as server:
                server.ehlo()
                server.login(user, password)
                server.send_message(msg)
                return
        except smtplib.SMTPAuthenticationError as exc:
            raise RuntimeError(
                "SMTP login failed on port 465 (535). "
                "Use a Gmail App Password: https://myaccount.google.com/apppasswords"
            ) from exc
        except (smtplib.SMTPException, OSError) as exc:
            errors.append(f"port 465: {exc}")

    joined = " | ".join(errors) or "unknown SMTP failure"
    raise RuntimeError(
        f"SMTP send failed ({joined}). "
        "If this mentions 'unexpectedly closed', it almost always means Gmail rejected "
        "a normal password — set a 16-character App Password in .env."
    )


def _send_via_smtp(
    *,
    to_email: str,
    code: str,
    role_label: str,
    settings: dict[str, Any],
    purpose: str = "login",
) -> None:
    if settings.get("placeholder_detected"):
        raise RuntimeError(
            "SMTP still has placeholder credentials (e.g. you@company.com / your-app-password). "
            "Put a real mailbox and a Gmail App Password in FULL_CODE/.env, then restart Streamlit."
        )
    if not settings.get("smtp_ready"):
        raise RuntimeError(
            "SMTP is incomplete. Set PHANTOMGUARD_SMTP_HOST, _USER, _PASSWORD (App Password), "
            "and _FROM in .env — or set PHANTOMGUARD_RESEND_API_KEY."
        )
    gmail_err = _gmail_app_password_required(settings)
    if gmail_err:
        raise RuntimeError(gmail_err)
    subject, body = _otp_email_copy(code=code, role_label=role_label, purpose=purpose)
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = settings["sender"]
    msg["To"] = to_email
    msg.set_content(body)
    _smtp_send_message(msg, settings)


def send_otp_email(
    *,
    to_email: str,
    code: str,
    role_label: str,
    settings: dict[str, Any] | None = None,
    purpose: str = "login",
    display_name: str = "",
) -> str:
    """Send OTP. Returns channel: `noteify` | `resend` | `smtp`. Raises RuntimeError on failure.

    `to_email` is always the recipient. Noteify JSON is only apikey/email/subject/body.
    `display_name` is HTML-only (Hello …) — never a Noteify API field.
    """
    cfg = settings or smtp_settings_from_env()
    if not cfg.get("configured"):
        raise RuntimeError(
            "Email delivery is not configured. Create FULL_CODE/.env with "
            "PHANTOMGUARD_NOTEIFY_API_KEY (preferred), or Resend, or SMTP — then restart Streamlit."
        )
    purpose = (purpose or "login").strip().lower()
    if cfg.get("noteify_api_key"):
        _send_via_noteify(
            to_email=to_email,
            code=code,
            role_label=role_label,
            settings=cfg,
            purpose=purpose,
            display_name=display_name,
        )
        return "noteify"
    if cfg.get("resend_api_key"):
        if not cfg.get("sender"):
            raise RuntimeError("Set PHANTOMGUARD_SMTP_FROM (or RESEND_FROM) for the From address.")
        _send_via_resend(
            to_email=to_email,
            code=code,
            role_label=role_label,
            settings=cfg,
            purpose=purpose,
        )
        return "resend"
    _send_via_smtp(
        to_email=to_email,
        code=code,
        role_label=role_label,
        settings=cfg,
        purpose=purpose,
    )
    return "smtp"
