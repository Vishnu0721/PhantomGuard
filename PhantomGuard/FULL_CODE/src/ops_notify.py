"""Phase 4 — Ops notification digests (email only).

Uses the same Noteify / Resend / SMTP stack as OTP, but sends plain ops digests
(not one-time codes). Does not change ranking or scored_panel.

Caps: max emails per day (config). SMS / FCM / Slack are Phase 6 stubs (off).
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from email.message import EmailMessage
from pathlib import Path
from typing import Any

import pandas as pd

from .adaptive_inspection import REC_INSPECT_NOW, attach_recommendations
from .cspi import build_cspi_candidates
from .email_otp import _smtp_send_message, smtp_settings_from_env  # noqa: SLF001
from .utils import get_logger

log = get_logger()


def send_plain_email(*, to_email: str, subject: str, body_text: str, body_html: str | None = None) -> str:
    """Send a non-OTP email via Noteify → Resend → SMTP. Returns channel name."""
    import json as _json
    import urllib.error
    import urllib.request

    cfg = smtp_settings_from_env()
    if not cfg.get("configured"):
        raise RuntimeError(
            "Email delivery is not configured. Set PHANTOMGUARD_NOTEIFY_API_KEY, Resend, or SMTP in .env."
        )
    to_email = (to_email or "").strip().lower()
    if not to_email or "@" not in to_email:
        raise RuntimeError("Invalid recipient email.")
    subject = (subject or "PhantomGuard ops")[:200]
    body_text = body_text or ""
    body_html = body_html or f"<pre style='font-family:system-ui'>{body_text}</pre>"

    if cfg.get("noteify_api_key"):
        payload = {
            "apikey": cfg["noteify_api_key"],
            "email": to_email,
            "subject": subject,
            "body": body_html,
        }
        url = (cfg.get("noteify_url") or "https://noteify.org/email/").strip()
        req = urllib.request.Request(
            url,
            data=_json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "User-Agent": "PhantomGuard/1.0 (+ops-notify)",
                "Accept": "application/json, text/plain, */*",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                if resp.status >= 300:
                    raise RuntimeError(f"Noteify returned HTTP {resp.status}")
        except urllib.error.HTTPError as exc:
            err = exc.read().decode("utf-8", errors="replace")[:300]
            raise RuntimeError(f"Noteify rejected ops mail ({exc.code}): {err}") from exc
        return "noteify"

    if cfg.get("resend_api_key"):
        sender = cfg.get("sender") or ""
        if not sender:
            raise RuntimeError("Set PHANTOMGUARD_SMTP_FROM for Resend From address.")
        payload = {
            "from": sender,
            "to": [to_email],
            "subject": subject,
            "text": body_text,
            "html": body_html,
        }
        req = urllib.request.Request(
            "https://api.resend.com/emails",
            data=_json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {cfg['resend_api_key']}",
                "Content-Type": "application/json",
                "User-Agent": "PhantomGuard/1.0 (+ops-notify)",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                if resp.status >= 300:
                    raise RuntimeError(f"Resend returned HTTP {resp.status}")
        except urllib.error.HTTPError as exc:
            err = exc.read().decode("utf-8", errors="replace")[:300]
            raise RuntimeError(f"Resend rejected ops mail ({exc.code}): {err}") from exc
        return "resend"

    if cfg.get("placeholder_detected") or not cfg.get("smtp_ready"):
        raise RuntimeError("SMTP incomplete or still using placeholders.")
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = cfg["sender"]
    msg["To"] = to_email
    msg.set_content(body_text)
    msg.add_alternative(body_html, subtype="html")
    _smtp_send_message(msg, cfg)
    return "smtp"


def _notify_cfg(cfg: dict | None) -> dict:
    return dict(((cfg or {}).get("innovations") or {}).get("ops_notify") or {})


def ops_notify_enabled(cfg: dict | None) -> bool:
    c = _notify_cfg(cfg)
    return bool(c.get("enabled", False))  # default off until operator opts in


def build_morning_digest(
    *,
    day: pd.Timestamp | str,
    alerts: pd.DataFrame,
    supply: pd.DataFrame,
    case_sla: dict[str, Any] | None,
    cfg: dict | None = None,
) -> dict[str, Any]:
    """Assemble digest sections (no send)."""
    day = pd.Timestamp(day).normalize()
    innov = (cfg or {}).get("innovations") or {}
    ad = innov.get("adaptive_inspection") or {}
    cspi_cfg = innov.get("cspi") or {}
    today = alerts[pd.to_datetime(alerts["date"]) == day].copy() if len(alerts) else alerts
    if len(today) and "recommendation" not in today.columns:
        today = attach_recommendations(
            today,
            as_of=day,
            count_now_ranks=int(ad.get("count_now_ranks", 5)),
        )
    if len(today) and "recommendation" in today.columns:
        inspect_now = today[today["recommendation"] == REC_INSPECT_NOW]
    else:
        inspect_now = today.iloc[0:0] if len(today) else today
    if len(today) and "rank" in today.columns:
        top5 = today[pd.to_numeric(today["rank"], errors="coerce") <= 5]
    else:
        top5 = today.iloc[0:0] if len(today) else today
    cspi = build_cspi_candidates(
        supply,
        day=day,
        min_stores=int(cspi_cfg.get("min_stores", 3)),
        max_peer_ratio=float(cspi_cfg.get("max_peer_ratio", 0.4)),
    )
    sla = case_sla or {}
    return {
        "day": day.strftime("%Y-%m-%d"),
        "n_top5": int(len(top5)),
        "n_inspect_now": int(len(inspect_now)) if len(inspect_now) else 0,
        "n_cspi": int(len(cspi)),
        "n_sla_overdue": int(sla.get("n_overdue") or 0),
        "top5_sample": top5.head(15)[["store_id", "sku_id", "product_name", "rank"]].to_dict("records")
        if len(top5) and {"store_id", "sku_id"}.issubset(top5.columns)
        else [],
        "cspi_sample": cspi.head(10)[["sku_id", "product_name", "n_stores"]].to_dict("records") if len(cspi) else [],
    }


def format_digest(payload: dict[str, Any]) -> tuple[str, str, str]:
    day = payload.get("day", "")
    subject = f"PhantomGuard ops · {day} · Top-5={payload.get('n_top5')} · CSPI={payload.get('n_cspi')} · SLA overdue={payload.get('n_sla_overdue')}"
    lines = [
        f"PhantomGuard morning digest — {day}",
        "",
        f"Top-5 shelf checks: {payload.get('n_top5')}",
        f"Adaptive INSPECT_NOW rows: {payload.get('n_inspect_now')}",
        f"CSPI chain cases: {payload.get('n_cspi')}",
        f"Case SLA overdue: {payload.get('n_sla_overdue')}",
        "",
        "Sample Top-5:",
    ]
    for r in payload.get("top5_sample") or []:
        lines.append(f"  #{r.get('rank')} {r.get('store_id')} {r.get('sku_id')} {r.get('product_name')}")
    lines += ["", "Sample CSPI:"]
    for r in payload.get("cspi_sample") or []:
        lines.append(f"  {r.get('sku_id')} stores={r.get('n_stores')} {r.get('product_name')}")
    lines += [
        "",
        "Advisory only — does not change official Precision@20 / Top-20 export.",
        "Open the dashboard → Priority Queue / Chain Investigations.",
    ]
    text = "\n".join(lines)
    html = (
        "<html><body><pre style='font-family:Segoe UI,system-ui,sans-serif;font-size:14px'>"
        + text.replace("&", "&amp;").replace("<", "&lt;")
        + "</pre></body></html>"
    )
    return subject, text, html


def _cap_path(paths_root: Path) -> Path:
    return Path(paths_root) / "reports" / "ops_notify_sent.jsonl"


def emails_sent_today(paths_root: Path, day: str | None = None) -> int:
    day = day or datetime.now(UTC).strftime("%Y-%m-%d")
    path = _cap_path(paths_root)
    if not path.exists():
        return 0
    n = 0
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if str(row.get("day")) == str(day):
            n += 1
    return n


def record_send(paths_root: Path, *, day: str, to_email: str, channel: str, subject: str) -> None:
    path = _cap_path(paths_root)
    path.parent.mkdir(parents=True, exist_ok=True)
    row = {
        "at": datetime.now(UTC).isoformat(),
        "day": day,
        "to": to_email,
        "channel": channel,
        "subject": subject[:120],
    }
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row) + "\n")


def send_morning_digest(
    *,
    to_email: str,
    payload: dict[str, Any],
    paths_root: Path,
    cfg: dict | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Send digest with daily cap. Returns result dict."""
    ncfg = _notify_cfg(cfg)
    max_per_day = int(ncfg.get("max_emails_per_day", 20))
    day = str(payload.get("day") or "")
    already = emails_sent_today(paths_root, day)
    if already >= max_per_day:
        return {"ok": False, "skipped": True, "reason": f"cap {max_per_day}/day reached ({already} sent)"}
    subject, text, html = format_digest(payload)
    if dry_run:
        return {"ok": True, "dry_run": True, "subject": subject, "body_preview": text[:500]}
    channel = send_plain_email(to_email=to_email, subject=subject, body_text=text, body_html=html)
    record_send(paths_root, day=day, to_email=to_email, channel=channel, subject=subject)
    log.info("ops digest sent via %s to %s", channel, to_email)
    return {"ok": True, "channel": channel, "subject": subject}
