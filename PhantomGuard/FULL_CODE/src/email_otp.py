"""Email OTP delivery for PhantomGuard sign-in.

Primary: SMTP STARTTLS (Gmail requires App Password + 2SV).
Optional: Resend HTTPS API (`PHANTOMGUARD_RESEND_API_KEY`) when SMTP is blocked
or credentials are awkward — more reliable on many hosts.

Never log the plaintext code. Credentials come from env / `.env` only.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import smtplib
import ssl
import urllib.error
import urllib.request
from email.message import EmailMessage
from typing import Any


OTP_LENGTH = 6
OTP_TTL_SECONDS = 5 * 60
OTP_MAX_ATTEMPTS = 5
OTP_SEND_MAX_PER_WINDOW = 3
OTP_SEND_WINDOW_SECONDS = 10 * 60
OTP_RESEND_COOLDOWN_SECONDS = 60

_PLACEHOLDER_PASSWORDS = {
    "", "your-app-password", "changeme", "password", "secret", "xxxx",
}


def generate_otp(length: int = OTP_LENGTH) -> str:
    upper = 10 ** length
    return f"{secrets.randbelow(upper):0{length}d}"


def hash_otp(code: str, *, salt: str) -> str:
    material = f"{salt}:{code}".encode("utf-8")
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
    except Exception:
        pass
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
    smtp_ready = bool(
        host and sender and user and password and not placeholder and gmail_app_password_ok
    )
    return {
        "configured": bool(smtp_ready or resend_key),
        "smtp_ready": smtp_ready,
        "host": host,
        "port": port,
        "user": user,
        "password": password,
        "sender": sender or (e.get("PHANTOMGUARD_RESEND_FROM") or "").strip(),
        "use_tls": use_tls,
        "resend_api_key": resend_key,
        "placeholder_detected": bool(placeholder and host),
        "needs_gmail_app_password": bool(gmail_host and password and not gmail_app_password_ok),
    }


def _send_via_resend(*, to_email: str, code: str, role_label: str, settings: dict[str, Any]) -> None:
    api_key = settings.get("resend_api_key") or ""
    sender = settings.get("sender") or ""
    if not api_key or not sender:
        raise RuntimeError(
            "Resend is not fully configured. Set PHANTOMGUARD_RESEND_API_KEY and "
            "PHANTOMGUARD_SMTP_FROM (or PHANTOMGUARD_RESEND_FROM)."
        )
    payload = {
        "from": sender,
        "to": [to_email],
        "subject": "PhantomGuard sign-in code",
        "text": (
            f"Your PhantomGuard verification code is: {code}\n\n"
            f"Role context: {role_label}\n"
            f"This code expires in {OTP_TTL_SECONDS // 60} minutes.\n"
            "If you did not request this, ignore the email.\n"
        ),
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


def _send_via_smtp(*, to_email: str, code: str, role_label: str, settings: dict[str, Any]) -> None:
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
    msg = EmailMessage()
    msg["Subject"] = "PhantomGuard sign-in code"
    msg["From"] = settings["sender"]
    msg["To"] = to_email
    msg.set_content(
        f"Your PhantomGuard verification code is: {code}\n\n"
        f"Role context: {role_label}\n"
        f"This code expires in {OTP_TTL_SECONDS // 60} minutes.\n"
        "If you did not request this, ignore the email.\n"
    )
    _smtp_send_message(msg, settings)


def send_otp_email(
    *,
    to_email: str,
    code: str,
    role_label: str,
    settings: dict[str, Any] | None = None,
) -> str:
    """Send OTP. Returns delivery channel used (`resend` or `smtp`). Raises RuntimeError on failure."""
    cfg = settings or smtp_settings_from_env()
    if not cfg.get("configured"):
        raise RuntimeError(
            "Email delivery is not configured. Create FULL_CODE/.env with either "
            "SMTP (Gmail App Password) or PHANTOMGUARD_RESEND_API_KEY, then restart Streamlit."
        )
    # Prefer Resend when configured — HTTPS delivery is more reliable than consumer SMTP.
    if cfg.get("resend_api_key"):
        if not cfg.get("sender"):
            raise RuntimeError("Set PHANTOMGUARD_SMTP_FROM (or RESEND_FROM) for the From address.")
        _send_via_resend(to_email=to_email, code=code, role_label=role_label, settings=cfg)
        return "resend"
    _send_via_smtp(to_email=to_email, code=code, role_label=role_label, settings=cfg)
    return "smtp"
