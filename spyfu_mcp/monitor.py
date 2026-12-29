"""Watchdog: tells the owner when something is broken or the budget is running out.

Runs as a daemon thread inside the server. On every pass it

- checks that SpyFu still accepts the API credentials (asked at most hourly),
- checks how much of the monthly budget is used, if one is set,
- checks that the email alert channel still works, if one is set,
- checks that any other servers listed in SPYFU_PEER_URLS answer /health,
- collects anything the server logged at ERROR level since the last pass
  (refused credentials, SpyFu outages, crashes in a tool).

A failed check is reported once when it starts (after two failed passes in a
row, so a redeploy does not raise an alarm), again every REMIND_HOURS while it
lasts, and once more when it clears. Logged errors are sent as a digest, at
most once per DIGEST_HOURS.
"""

from __future__ import annotations

import collections
import logging
import os
import threading
import urllib.request
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Deque, Dict, Iterable, List, Optional, Tuple

logger = logging.getLogger("spyfu_mcp.monitor")

CheckResult = Tuple[bool, str]  # (ok, detail)
Check = Callable[[], CheckResult]
Sender = Callable[[str, str], bool]  # (subject, body) -> delivered


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, "") or default)
    except ValueError:
        return default


def enabled() -> bool:
    return (os.getenv("SPYFU_MONITOR", "on") or "on").strip().lower() not in {
        "0",
        "off",
        "false",
        "no",
    }


def server_name() -> str:
    return os.getenv("RAILWAY_SERVICE_NAME") or os.getenv("SPYFU_MCP_PUBLIC_URL") or "this server"


# --------------------------------------------------------------------- error capture


class ErrorCapture(logging.Handler):
    """Remembers recent ERROR-level log lines so they can be reported."""

    def __init__(self, keep: int = 20) -> None:
        super().__init__(level=logging.ERROR)
        self._lock = threading.Lock()
        self._recent: Deque[str] = collections.deque(maxlen=keep)
        self._count = 0

    def emit(self, record: logging.LogRecord) -> None:
        try:
            if record.name.startswith("spyfu_mcp.monitor"):
                return  # never report our own reporting problems in a loop
            if record.name.startswith("fastmcp.") and str(record.msg).startswith(
                "Error calling tool"
            ):
                # FastMCP logs every refused tool call here, including a typo
                # by the caller. spyfu_mcp.api and the server's ReportCrashes
                # log the ones worth an alert, at ERROR.
                return
            when = datetime.fromtimestamp(record.created, tz=timezone.utc).strftime(
                "%Y-%m-%d %H:%M UTC"
            )
            text = record.getMessage().replace("\n", " ")[:300]
            with self._lock:
                self._count += 1
                self._recent.append(f"{when}  {record.name}: {text}")
        except Exception:  # logging must never raise
            pass

    def drain(self) -> Tuple[int, List[str]]:
        with self._lock:
            count, lines = self._count, list(self._recent)
            self._count = 0
            self._recent.clear()
        return count, lines


# ---------------------------------------------------------------------------- checks


def alert_channel_check() -> Check:
    """Can the server still sign in to the mail account?"""

    def run() -> CheckResult:
        from spyfu_mcp import alerts

        return alerts.check()

    return run


def peer_check(url: str) -> Check:
    target = url.rstrip("/") + "/health"

    def run() -> CheckResult:
        try:
            with urllib.request.urlopen(target, timeout=15) as response:  # noqa: S310
                if response.status == 200:
                    return True, "ok"
                return False, f"answered with status {response.status}"
        except Exception as error:  # noqa: BLE001
            return False, f"{type(error).__name__}: {str(error)[:200]}"

    return run


def budget_check(ledger) -> Check:
    """Fails once most of the monthly budget is used."""
    from spyfu_mcp.budget import WARN_AT

    def run() -> CheckResult:
        row_cap = getattr(ledger, "row_cap", 0)
        if row_cap > 0:
            used = ledger.month()["rows"]
            if used >= row_cap:
                return False, (
                    f"{used:,} of the {row_cap:,} monthly rows are used. Calls are refused "
                    "until next month or until SPYFU_MONTHLY_ROW_LIMIT is raised."
                )
            if used >= row_cap * WARN_AT:
                return False, f"{used:,} of the {row_cap:,} monthly rows are used."
        if ledger.cap <= 0:
            return True, "ok" if row_cap > 0 else "no budget set"
        spent = ledger.spent()
        if spent >= ledger.cap:
            return False, (
                f"About ${spent:.2f} of the ${ledger.cap:.2f} monthly budget is used. "
                "Calls that cost money are refused until next month or until "
                "SPYFU_MONTHLY_BUDGET_USD is raised."
            )
        if spent >= ledger.cap * WARN_AT:
            return False, f"About ${spent:.2f} of the ${ledger.cap:.2f} monthly budget is used."
        return True, "ok"

    return run


def default_checks(ledger=None) -> Dict[str, Check]:
    from spyfu_mcp import alerts, api

    checks: Dict[str, Check] = {}
    if alerts.smtp_configured():
        checks["Alert email channel"] = alert_channel_check()
    if not api.missing_credentials():
        checks["SpyFu API credentials"] = api.check
    if ledger is not None and (ledger.cap > 0 or getattr(ledger, "row_cap", 0) > 0):
        checks["SpyFu monthly budget"] = budget_check(ledger)
    for url in (os.getenv("SPYFU_PEER_URLS", "") or "").split(","):
        url = url.strip()
        if url:
            checks[f"Other server {url}"] = peer_check(url)
    return checks


def default_sender(subject: str, body: str) -> bool:
    from spyfu_mcp import alerts

    return alerts.send(subject, body)


# --------------------------------------------------------------------------- monitor


class Monitor(threading.Thread):
    def __init__(
        self,
        checks: Dict[str, Check],
        sender: Sender,
        capture: Optional[ErrorCapture] = None,
        *,
        interval: Optional[timedelta] = None,
        remind_after: Optional[timedelta] = None,
        digest_every: Optional[timedelta] = None,
        failures_before_alert: int = 2,
        name: Optional[str] = None,
    ) -> None:
        super().__init__(name="spyfu-monitor", daemon=True)
        self.checks = checks
        self.sender = sender
        self.capture = capture
        self.interval = interval or timedelta(minutes=_env_int("SPYFU_MONITOR_MINUTES", 10))
        self.remind_after = remind_after or timedelta(
            hours=_env_int("SPYFU_MONITOR_REMIND_HOURS", 24)
        )
        self.digest_every = digest_every or timedelta(
            hours=_env_int("SPYFU_MONITOR_DIGEST_HOURS", 24)
        )
        self.failures_before_alert = max(1, failures_before_alert)
        self.server = name or server_name()
        self._fail_streak: Dict[str, int] = {}
        self._alerted_at: Dict[str, datetime] = {}  # problems the owner knows about
        self._pending_errors: List[str] = []
        self._pending_error_count = 0
        self._last_digest: Optional[datetime] = None
        self._stop_event = threading.Event()

    def stop(self) -> None:
        self._stop_event.set()

    def run(self) -> None:
        logger.info(
            "Watchdog started: %s check(s) every %s", len(self.checks), self.interval
        )
        self._stop_event.wait(60)  # let the server finish starting
        while not self._stop_event.is_set():
            try:
                self.tick()
            except Exception:  # noqa: BLE001
                logger.warning("Watchdog pass failed; will retry", exc_info=True)
            self._stop_event.wait(self.interval.total_seconds())

    # One pass. Returns the subjects of the emails it sent (for tests and logs).
    def tick(self, now: Optional[datetime] = None) -> List[str]:
        now = now or datetime.now(timezone.utc)
        sent: List[str] = []

        new_problems: List[Tuple[str, str]] = []
        reminders: List[Tuple[str, str]] = []
        recovered: List[str] = []
        for label, check in self.checks.items():
            try:
                ok, detail = check()
            except Exception as error:  # noqa: BLE001
                ok, detail = False, f"{type(error).__name__}: {str(error)[:200]}"
            if ok:
                self._fail_streak[label] = 0
                if label in self._alerted_at:
                    del self._alerted_at[label]
                    recovered.append(label)
                continue
            self._fail_streak[label] = self._fail_streak.get(label, 0) + 1
            if self._fail_streak[label] < self.failures_before_alert:
                continue
            if label not in self._alerted_at:
                new_problems.append((label, detail))
            elif now - self._alerted_at[label] >= self.remind_after:
                reminders.append((label, detail))

        if new_problems or reminders:
            problems = new_problems + reminders
            word = "Problem" if new_problems else "Still broken"
            subject = f"SpyFu MCP alert: {word.lower()} on {self.server}"
            lines = [f"{word} found by the watchdog on {self.server}:", ""]
            for label, detail in problems:
                lines += [f"- {label}", f"  {detail}"]
            lines += ["", "You will get another email when this clears."]
            if self._send(subject, "\n".join(lines)):
                sent.append(subject)
                for label, _ in problems:
                    self._alerted_at[label] = now

        if recovered:
            subject = f"SpyFu MCP: resolved on {self.server}"
            body = "These are working again:\n\n" + "\n".join(f"- {r}" for r in recovered)
            if self._send(subject, body):
                sent.append(subject)

        if self.capture is not None:
            count, lines = self.capture.drain()
            self._pending_error_count += count
            self._pending_errors = (self._pending_errors + lines)[-20:]
        digest_due = self._last_digest is None or now - self._last_digest >= self.digest_every
        if self._pending_error_count and digest_due:
            subject = (
                f"SpyFu MCP: {self._pending_error_count} error(s) logged on {self.server}"
            )
            body = "\n".join(
                [
                    f"The server logged {self._pending_error_count} error(s) since the last report.",
                    "Most recent:",
                    "",
                    *self._pending_errors,
                    "",
                    "The full log is in your hosting dashboard.",
                ]
            )
            if self._send(subject, body):
                sent.append(subject)
                self._last_digest = now
                self._pending_errors, self._pending_error_count = [], 0
        return sent

    def _send(self, subject: str, body: str) -> bool:
        try:
            delivered = bool(self.sender(subject, body))
        except Exception as error:  # noqa: BLE001
            delivered = False
            logger.warning("Could not send alert (%s): %s", type(error).__name__, error)
        if delivered:
            logger.info("Alert sent: %s", subject)
        else:
            logger.warning("Alert NOT delivered: %s", subject)
        return delivered


def start(ledger=None) -> Optional[Monitor]:
    """Install error capture and start the watchdog. Returns None if disabled."""
    if not enabled():
        return None
    from spyfu_mcp import alerts

    if not alerts.is_configured():
        return None  # nothing to send alerts with
    capture = ErrorCapture()
    logging.getLogger().addHandler(capture)
    monitor = Monitor(default_checks(ledger), default_sender, capture)
    monitor.start()
    return monitor
