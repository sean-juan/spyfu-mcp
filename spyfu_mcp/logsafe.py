"""Keep secrets out of the logs.

Two things could otherwise be written to a log:

- During Google sign-in, the web server's access log records request addresses
  that carry a one-time code and transaction IDs in their query string.
- In secret-url mode the secret is part of every request address, and of the
  line the server prints when it starts.

`install()` replaces both before any line is written, on every logger.
"""

from __future__ import annotations

import logging
import re
from typing import Optional

REDACTED = "[redacted]"

SENSITIVE_PARAMS = (
    "code",
    "state",
    "txn_id",
    "token",
    "access_token",
    "refresh_token",
    "id_token",
    "client_secret",
    "code_verifier",
    "code_challenge",
    "api_key",
)

_PATTERN = re.compile(
    r"(?P<lead>[?&](?:" + "|".join(SENSITIVE_PARAMS) + r")=)[^&\s\"]*",
    re.IGNORECASE,
)

_secret: Optional[str] = None
_installed = False


def redact(text: str) -> str:
    """Replace the URL secret and the values of sensitive query parameters."""
    if _secret and _secret in text:
        text = text.replace(_secret, REDACTED)
    if "?" in text:
        text = _PATTERN.sub(lambda m: m.group("lead") + REDACTED, text)
    return text


def _clean(value):
    return redact(value) if isinstance(value, str) else value


def install(secret: Optional[str] = None) -> None:
    """Redact every log record from now on (safe to call more than once)."""
    global _secret, _installed
    _secret = secret or None
    if _installed:
        return
    original = logging.getLogRecordFactory()

    def factory(*args, **kwargs):
        record = original(*args, **kwargs)
        try:
            if isinstance(record.msg, str):
                record.msg = redact(record.msg)
            if isinstance(record.args, tuple):
                record.args = tuple(_clean(a) for a in record.args)
            elif isinstance(record.args, dict):
                record.args = {k: _clean(v) for k, v in record.args.items()}
        except Exception:  # logging must never break a request
            pass
        return record

    logging.setLogRecordFactory(factory)
    _installed = True
