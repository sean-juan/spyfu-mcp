import logging
from datetime import datetime, timedelta, timezone

from spyfu_mcp.monitor import ErrorCapture, Monitor

NOW = datetime(2026, 11, 15, 12, 0, tzinfo=timezone.utc)
MIN = timedelta(minutes=10)


class Outbox:
    def __init__(self, works=True):
        self.works = works
        self.mail = []

    def __call__(self, subject, body):
        if not self.works:
            return False
        self.mail.append((subject, body))
        return True


class Switch:
    """A check whose result the test can flip."""

    def __init__(self, ok=True, detail="boom"):
        self.ok, self.detail = ok, detail

    def __call__(self):
        return self.ok, "ok" if self.ok else self.detail


def _monitor(checks, outbox, capture=None):
    return Monitor(checks, outbox, capture, interval=MIN, name="test-server")


def test_healthy_checks_send_nothing():
    outbox = Outbox()
    monitor = _monitor({"a": Switch()}, outbox)
    for i in range(5):
        monitor.tick(NOW + i * MIN)
    assert outbox.mail == []


def test_one_failed_pass_is_ignored_two_in_a_row_alert_once():
    outbox, check = Outbox(), Switch(ok=False, detail="invalid_grant")
    monitor = _monitor({"Service account access": check}, outbox)
    assert monitor.tick(NOW) == []
    assert len(monitor.tick(NOW + MIN)) == 1
    monitor.tick(NOW + 2 * MIN)
    monitor.tick(NOW + 3 * MIN)
    assert len(outbox.mail) == 1
    subject, body = outbox.mail[0]
    assert "alert" in subject and "test-server" in subject
    assert "Service account access" in body and "invalid_grant" in body


def test_a_blip_that_recovers_never_alerts():
    outbox, check = Outbox(), Switch(ok=False)
    monitor = _monitor({"a": check}, outbox)
    monitor.tick(NOW)
    check.ok = True
    monitor.tick(NOW + MIN)
    check.ok = False
    monitor.tick(NOW + 2 * MIN)
    assert outbox.mail == []


def test_recovery_is_announced_once():
    outbox, check = Outbox(), Switch(ok=False)
    monitor = _monitor({"Other server": check}, outbox)
    monitor.tick(NOW)
    monitor.tick(NOW + MIN)
    check.ok = True
    monitor.tick(NOW + 2 * MIN)
    monitor.tick(NOW + 3 * MIN)
    assert [s for s, _ in outbox.mail][1].startswith("SpyFu MCP: resolved")
    assert len(outbox.mail) == 2


def test_long_outage_is_reminded_daily():
    outbox = Outbox()
    monitor = _monitor({"a": Switch(ok=False)}, outbox)
    monitor.tick(NOW)
    monitor.tick(NOW + MIN)
    monitor.tick(NOW + timedelta(hours=23))
    assert len(outbox.mail) == 1
    monitor.tick(NOW + timedelta(hours=25))
    assert len(outbox.mail) == 2
    assert "still broken" in outbox.mail[1][0]


def test_undelivered_alert_is_tried_again_next_pass():
    outbox = Outbox(works=False)
    monitor = _monitor({"a": Switch(ok=False)}, outbox)
    monitor.tick(NOW)
    monitor.tick(NOW + MIN)
    outbox.works = True
    monitor.tick(NOW + 2 * MIN)
    assert len(outbox.mail) == 1


def test_a_check_that_raises_counts_as_failed_and_does_not_stop_others():
    def broken():
        raise RuntimeError("kaboom")

    outbox = Outbox()
    monitor = _monitor({"broken": broken, "fine": Switch()}, outbox)
    monitor.tick(NOW)
    monitor.tick(NOW + MIN)
    assert len(outbox.mail) == 1
    assert "kaboom" in outbox.mail[0][1] and "fine" not in outbox.mail[0][1]


def test_logged_errors_are_sent_as_a_digest_at_most_daily():
    capture = ErrorCapture()
    log = logging.getLogger("some.tool")
    log.addHandler(capture)
    try:
        outbox = Outbox()
        monitor = _monitor({}, outbox, capture)
        log.warning("not an error")
        monitor.tick(NOW)
        assert outbox.mail == []

        log.error("Drive call failed: %s", "HttpError 500")
        monitor.tick(NOW + MIN)
        assert len(outbox.mail) == 1
        assert "1 error(s) logged" in outbox.mail[0][0]
        assert "Drive call failed: HttpError 500" in outbox.mail[0][1]

        log.error("second")
        log.error("third")
        monitor.tick(NOW + 2 * MIN)
        assert len(outbox.mail) == 1  # held until the next daily digest
        monitor.tick(NOW + timedelta(hours=25))
        assert len(outbox.mail) == 2
        assert "2 error(s) logged" in outbox.mail[1][0]
    finally:
        log.removeHandler(capture)


def test_the_watchdogs_own_log_lines_are_not_reported():
    capture = ErrorCapture()
    log = logging.getLogger("spyfu_mcp.monitor")
    log.addHandler(capture)
    try:
        log.error("could not send alert")
        assert capture.drain() == (0, [])
    finally:
        log.removeHandler(capture)


def test_budget_check_warns_at_80_percent_and_says_when_calls_are_refused(tmp_path):
    from spyfu_mcp.budget import Ledger
    from spyfu_mcp.monitor import budget_check

    ledger = Ledger(str(tmp_path), cap=10.0)
    check = budget_check(ledger)
    assert check() == (True, "ok")
    ledger.record(rows=3000, cost=8.5)
    ok, detail = check()
    assert not ok and "$8.50 of the $10.00" in detail and "refused" not in detail
    ledger.record(rows=1000, cost=2.0)
    ok, detail = check()
    assert not ok and "refused" in detail


def test_no_budget_means_no_budget_check(tmp_path, monkeypatch):
    from spyfu_mcp import monitor
    from spyfu_mcp.budget import Ledger

    for name in ("SPYFU_API_ID", "SPYFU_SECRET_KEY", "SPYFU_PEER_URLS", "SPYFU_ALERT_SMTP_HOST"):
        monkeypatch.delenv(name, raising=False)
    assert monitor.default_checks(Ledger(str(tmp_path), cap=0)) == {}
    assert list(monitor.default_checks(Ledger(str(tmp_path), cap=5))) == ["SpyFu monthly budget"]


def test_budget_check_also_watches_a_monthly_row_limit(tmp_path, monkeypatch):
    from spyfu_mcp import monitor
    from spyfu_mcp.budget import Ledger

    for name in ("SPYFU_API_ID", "SPYFU_SECRET_KEY", "SPYFU_PEER_URLS", "SPYFU_ALERT_SMTP_HOST"):
        monkeypatch.delenv(name, raising=False)
    ledger = Ledger(str(tmp_path), row_cap=10000)
    assert list(monitor.default_checks(ledger)) == ["SpyFu monthly budget"]
    check = monitor.budget_check(ledger)
    assert check() == (True, "ok")
    ledger.record(rows=8500, cost=0)
    assert check() == (False, "8,500 of the 10,000 monthly rows are used.")
    ledger.record(rows=1500, cost=0)
    ok, detail = check()
    assert not ok and "refused" in detail
