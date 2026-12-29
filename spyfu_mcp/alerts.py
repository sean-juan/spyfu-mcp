"""Sends alerts to the owner, by webhook, by email, or both.

Webhook (SPYFU_ALERT_WEBHOOK_URL): works with Slack and Discord incoming
webhooks, and with anything else that accepts a JSON POST.

Email (SPYFU_ALERT_SMTP_HOST and friends): any SMTP account, for example a
Gmail address with an app password. Some hosts block outgoing SMTP; if email
alerts never arrive, use a webhook.

With neither set, problems only appear in the log, and the server says so
when it starts.
"""

from __future__ import annotations

import json
import logging
import os
import smtplib
import ssl
import urllib.request
from email.message import EmailMessage
from typing import Tuple

logger = logging.getLogger("spyfu_mcp.monitor.alerts")

WEBHOOK_ENV = "SPYFU_ALERT_WEBHOOK_URL"
MAX_WEBHOOK_CHARS = 1900  # Discord refuses messages over 2,000 characters


def _env(name: str) -> str:
    return (os.getenv(name) or "").strip()


def webhook_configured() -> bool:
    return _env(WEBHOOK_ENV).startswith("https://")


def smtp_configured() -> bool:
    return bool(_env("SPYFU_ALERT_SMTP_HOST") and "@" in _env("SPYFU_ALERT_EMAIL_TO"))


def is_configured() -> bool:
    return webhook_configured() or smtp_configured()


def _smtp():
    host = _env("SPYFU_ALERT_SMTP_HOST")
    port = int(_env("SPYFU_ALERT_SMTP_PORT") or 587)
    context = ssl.create_default_context()
    if port == 465:
        server = smtplib.SMTP_SSL(host, port, timeout=30, context=context)
    else:
        server = smtplib.SMTP(host, port, timeout=30)
        server.starttls(context=context)
    user = _env("SPYFU_ALERT_SMTP_USER")
    if user:
        server.login(user, os.getenv("SPYFU_ALERT_SMTP_PASSWORD") or "")
    return server


def check() -> Tuple[bool, str]:
    """Can the server still sign in to the mail account? (Sends nothing.)"""
    if not smtp_configured():
        return True, "no email channel"
    try:
        with _smtp() as server:
            server.noop()
        return True, "ok"
    except Exception as error:  # noqa: BLE001
        return False, f"{type(error).__name__}: {str(error)[:200]}"


def _send_webhook(subject: str, body: str) -> bool:
    text = f"{subject}\n\n{body}"[:MAX_WEBHOOK_CHARS]
    # "text" is what Slack reads, "content" what Discord reads.
    data = json.dumps({"text": text, "content": text}).encode("utf-8")
    request = urllib.request.Request(  # noqa: S310 (https only, checked above)
        _env(WEBHOOK_ENV), data=data, method="POST",
        headers={"Content-Type": "application/json", "User-Agent": "spyfu-mcp"},
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310
            response.read()
        return True
    except Exception as error:  # noqa: BLE001
        logger.warning("Alert webhook failed: %s", type(error).__name__)
        return False


def _send_email(subject: str, body: str) -> bool:
    to = _env("SPYFU_ALERT_EMAIL_TO")
    sender = _env("SPYFU_ALERT_EMAIL_FROM") or _env("SPYFU_ALERT_SMTP_USER") or to
    message = EmailMessage()
    message["From"], message["To"], message["Subject"] = sender, to, subject[:200]
    message.set_content(body)
    try:
        with _smtp() as server:
            server.send_message(message)
        return True
    except Exception as error:  # noqa: BLE001
        logger.warning("Alert email failed: %s: %s", type(error).__name__, str(error)[:200])
        return False


def send(subject: str, body: str) -> bool:
    """Tell the owner. True if at least one channel delivered it."""
    delivered = False
    if webhook_configured():
        delivered = _send_webhook(subject, body) or delivered
    if smtp_configured():
        delivered = _send_email(subject, body) or delivered
    return delivered
