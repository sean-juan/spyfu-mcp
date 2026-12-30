import json

import pytest
from fastmcp.exceptions import ToolError

from spyfu_mcp.budget import Ledger, month_key

from .conftest import call_tool


def test_the_total_survives_a_restart(tmp_path):
    first = Ledger(str(tmp_path), cap=10)
    first.record(rows=200, cost=0.4)
    first.record(rows=50, cost=0.15)
    again = Ledger(str(tmp_path), cap=10)
    assert again.month() == {"calls": 2, "rows": 250, "estimated_cost_usd": 0.55}
    assert again.remaining() == 9.45
    assert list(json.loads((tmp_path / "spend.json").read_text())) == [month_key()]


def test_no_cap_means_nothing_is_refused(tmp_path):
    ledger = Ledger(str(tmp_path))
    ledger.record(rows=10**6, cost=5000)
    assert ledger.remaining() is None and ledger.refusal(10**6) is None


def test_a_call_that_could_pass_the_cap_is_refused_with_the_numbers(tmp_path):
    ledger = Ledger(str(tmp_path), cap=1.0)
    ledger.record(rows=300, cost=0.9)
    assert ledger.refusal(0.05) is None
    assert "could cost up to $0.30" in ledger.refusal(0.30)
    ledger.record(rows=100, cost=0.2)
    assert "used up" in ledger.refusal(0.0001)


def test_a_folder_that_cannot_be_written_is_reported_not_fatal(tmp_path, caplog):
    blocker = tmp_path / "file"
    blocker.write_text("not a folder")
    ledger = Ledger(str(blocker / "inside"), cap=5)
    ledger.record(rows=10, cost=0.01)
    assert ledger.spent() == 0.01  # still counted for as long as the server runs
    assert "monthly cap is not reliable" in caplog.text


def test_over_budget_tools_send_nothing_to_spyfu(fake, build):
    mcp = build(budget=0.05, SPYFU_MAX_ROWS=1000)
    # 20 rows of ad history at $3 per 1,000 = $0.06: more than the whole budget.
    with pytest.raises(ToolError, match="Nothing was sent"):
        call_tool(mcp, "spyfu_ad_history", {"domain": "example.com"})
    assert fake.requests == []
    # 10 rows = $0.03 fits, and is then counted.
    out = call_tool(mcp, "spyfu_ad_history", {"domain": "example.com", "limit": 10})
    assert out["cost"] == {"rows": 10, "estimated_usd": 0.03, "usd_per_1000_rows": 3.0}
    assert mcp.ledger.remaining() == 0.02
    with pytest.raises(ToolError, match="could cost up to"):
        call_tool(mcp, "spyfu_ad_history", {"domain": "example.com", "limit": 10})
    assert len(fake.requests) == 1


def test_the_usage_tool_still_works_when_the_budget_is_spent(fake, build):
    mcp = build(budget=0.01)
    mcp.ledger.record(rows=100, cost=0.5)
    fake.replies["/accounts_api/v2/usage/month/" + month_key()] = (200, {"rowsReturned": 100, "finalCost": 0.5})
    out = call_tool(mcp, "spyfu_usage")
    assert out["this_server"]["budget_left_usd"] == 0.0
    assert out["spyfu_account"] == {"rowsReturned": 100, "finalCost": 0.5}


def test_two_copies_sharing_a_folder_add_to_one_total(tmp_path):
    # Found live: the desktop app's copy did not see what a second copy had recorded.
    first, second = Ledger(str(tmp_path), row_cap=10), Ledger(str(tmp_path), row_cap=10)
    first.record(4, 0.01)
    second.record(3, 0.01)
    first.record(2, 0.01)
    assert first.month()["rows"] == second.month()["rows"] == 9
    assert second.rows_left() == 1 and Ledger(str(tmp_path)).month()["calls"] == 3

