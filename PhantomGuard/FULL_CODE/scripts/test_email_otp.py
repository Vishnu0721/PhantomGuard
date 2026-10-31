"""Verify OTP mail delivery without starting Streamlit (Phase 0 precondition).

  # Recipient can be ANY inbox — not limited to the SMTP/Resend "from" address:
  py -3.11 scripts/test_email_otp.py --to alice@gmail.com
  py -3.11 scripts/test_email_otp.py --to bob@outlook.com

See docs/AUTH_OTP.md (from vs to).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.email_otp import generate_otp, send_otp_email, smtp_settings_from_env  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(
        description="Send a one-off OTP to --to (proves multi-recipient delivery).",
    )
    ap.add_argument(
        "--to",
        required=True,
        help="Recipient inbox (To:). Independent of PHANTOMGUARD_SMTP_FROM / Resend from.",
    )
    args = ap.parse_args()
    settings = smtp_settings_from_env()
    print("configured:", settings.get("configured"))
    print("smtp_ready:", settings.get("smtp_ready"))
    print("resend:", bool(settings.get("resend_api_key")))
    print("host:", settings.get("host") or "(none)")
    print("user:", settings.get("user") or "(none)")
    print("from (sender):", settings.get("sender") or "(none)")
    print("to (recipient):", args.to.strip().lower())
    print("placeholder:", settings.get("placeholder_detected"))
    using_resend = bool(settings.get("resend_api_key"))
    pwd = settings.get("password") or ""
    if using_resend:
        print("channel: resend (SMTP Gmail check skipped)")
    else:
        print("password_len:", len(pwd), "(Gmail App Passwords are usually 16 letters)")
    if not settings.get("configured"):
        print(
            "FAIL: mail not configured. Set PHANTOMGUARD_RESEND_API_KEY or Gmail App Password in FULL_CODE/.env.",
            file=sys.stderr,
        )
        print("Also clear stale PowerShell vars: Remove-Item Env:PHANTOMGUARD_SMTP_*", file=sys.stderr)
        return 2
    # Only enforce Gmail App Password when we will actually use SMTP.
    if not using_resend:
        cleaned = pwd.replace(" ", "")
        if "gmail.com" in (settings.get("host") or "").lower() and not (len(cleaned) == 16 and cleaned.isalpha()):
            print(
                "BLOCKED: Gmail needs a 16-letter App Password in PHANTOMGUARD_SMTP_PASSWORD.\n"
                "Your current value length is "
                f"{len(cleaned)} — that is almost certainly your normal Gmail password.\n"
                "Create one here: https://myaccount.google.com/apppasswords\n"
                "Or use Path B: set PHANTOMGUARD_RESEND_API_KEY and PHANTOMGUARD_SMTP_FROM="
                "onboarding@resend.dev",
                file=sys.stderr,
            )
            return 2
    code = generate_otp()
    try:
        channel = send_otp_email(
            to_email=args.to.strip().lower(),
            code=code,
            role_label="Mail test",
            settings=settings,
        )
    except Exception as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1
    print(f"OK: sent via {channel}. Check inbox/spam for code {code} (test only — printed here).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
