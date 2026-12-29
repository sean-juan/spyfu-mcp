import asyncio
import logging

import pytest
from fastmcp.exceptions import ToolError

from spyfu_mcp import api
from spyfu_mcp.endpoints import ENDPOINTS

from .conftest import BASIC, SECRET_KEY


def run(coroutine):
    return asyncio.run(coroutine)


def test_credentials_go_in_a_header_never_in_the_address(fake):
    reply = run(api.call("competitors_ppc", {"domain": "example.com", "pageSize": 3}))
    path, params, authorization = fake.requests[0]
    assert path == "/competitors_api/v2/ppc/getTopCompetitors"
    assert authorization == BASIC
    assert "api_key" not in params and SECRET_KEY not in str(params)
    assert reply.rows == 3 and reply.price == 0.20
    assert reply.cost == pytest.approx(3 * 0.20 / 1000)


def test_empty_values_are_left_out_and_booleans_are_lower_case(fake):
    run(api.call("kombat_ppc", {
        "includeDomainsCsv": "a.com,b.com", "excludeDomainsCsv": None,
        "isIntersection": True, "sortBy": "",
    }))
    assert fake.requests[0][1] == {"includeDomainsCsv": "a.com,b.com", "isIntersection": "true"}


def test_a_parameter_that_is_not_on_the_endpoints_list_is_a_bug(fake):
    with pytest.raises(KeyError, match="not in this endpoint's parameter list"):
        run(api.call("competitors_ppc", {"domain": "example.com", "madeUp": 1}))
    assert fake.requests == []


def test_no_credentials_means_no_request_and_a_clear_message(fake, monkeypatch):
    monkeypatch.delenv(api.KEY_ENV)
    with pytest.raises(ToolError, match="no SpyFu API credentials"):
        run(api.call("seo_live_stats", {"query": "example.com"}))
    assert fake.requests == []


def test_rate_limit_is_retried_after_the_wait_spyfu_asks_for(fake):
    fake.queue = [
        (429, {"error": "rate_limited"}, {"Retry-After": "1"}),
        (429, {"error": "rate_limited"}, {"Retry-After": "60"}),
    ]
    reply = run(api.call("seo_live_stats", {"query": "example.com"}))
    assert len(fake.requests) == 3 and reply.rows == 1
    assert fake.waits == [1.0, api.MAX_WAIT_SECONDS]  # a long wait is capped


def test_rate_limit_that_does_not_clear_is_reported_as_an_error(fake, caplog):
    fake.queue = [(429, {}, {})] * api.MAX_ATTEMPTS
    with caplog.at_level(logging.WARNING), pytest.raises(ToolError, match="rate-limiting"):
        run(api.call("seo_live_stats", {"query": "example.com"}))
    assert len(fake.requests) == api.MAX_ATTEMPTS
    assert [r.levelname for r in caplog.records if r.name == "spyfu_mcp.api"] == ["ERROR"]


def test_refused_credentials_are_an_error_the_owner_hears_about(fake, monkeypatch, caplog):
    monkeypatch.setenv(api.KEY_ENV, "wrong")
    with caplog.at_level(logging.WARNING), pytest.raises(ToolError, match="refused this server's API credentials"):
        run(api.call("seo_live_stats", {"query": "example.com"}))
    assert len(fake.requests) == 1  # not retried
    assert caplog.records[-1].levelname == "ERROR"
    assert "wrong" not in caplog.text


def test_a_bad_request_is_the_callers_mistake_not_an_alert(fake, caplog):
    path = ENDPOINTS["seo_keywords"].path
    fake.replies[path] = (400, {"message": "searchType is required"})
    with caplog.at_level(logging.WARNING), pytest.raises(ToolError, match="searchType is required"):
        run(api.call("seo_keywords", {"query": "example.com"}))
    assert [r.levelname for r in caplog.records if r.name == "spyfu_mcp.api"] == ["WARNING"]


def test_spyfu_outage_is_retried_then_reported(fake, caplog):
    fake.queue = [(503, {}, {})] * api.MAX_ATTEMPTS
    with caplog.at_level(logging.WARNING), pytest.raises(ToolError, match="problem on its side"):
        run(api.call("seo_live_stats", {"query": "example.com"}))
    assert len(fake.requests) == api.MAX_ATTEMPTS
    assert caplog.records[-1].levelname == "ERROR"


@pytest.mark.parametrize("data, rows", [
    ({"resultCount": 7, "results": [1, 2]}, 7),
    ({"results": [1, 2, 3]}, 3),
    ({"domain": "example.com", "monthlyOrganicClicks": 5}, 1),
    ([{"day": 1}, {"day": 2}], 2),
    ({"resultCount": 0, "results": []}, 0),
    # as SpyFu's own usage report counts them: resultCount, whatever else the reply carries
    ({"resultCount": 1, "domain": "example.com", "results": [{"m": 10}, {"m": 11}]}, 1),
    ({"resultCount": 2, "domains": [1, 2], "topAds": [1, 2, 3, 4, 5]}, 2),
])
def test_rows_billed_are_read_from_the_reply(data, rows):
    assert api.count_rows(data) == rows


def test_credential_check_uses_the_free_usage_endpoint(fake):
    assert api.check(force=True) == (True, "ok")
    assert fake.paths[0].startswith("/accounts_api/v2/usage/month/")
    assert api.check_credentials("id", "wrong")[0] is False
    assert api.check_credentials("", "")[0] is False


def test_a_validation_failure_says_what_was_wrong_not_just_that_something_was(fake):
    fake.queue.append((400, {
        "title": "One or more validation errors occurred.", "status": 400,
        "errors": {"StartDate": ["Cannot return history before October 2020"],
                   "EndDate": ["Cannot return history before October 2020"]},
    }, {}))
    with pytest.raises(ToolError, match="Cannot return history before October 2020") as caught:
        run(api.call("history_domain", {"domain": "example.com"}))
    assert str(caught.value).count("October 2020") == 1
