import pytest
from fastmcp.exceptions import ToolError

from spyfu_mcp import config
from spyfu_mcp.endpoints import ENDPOINTS

from .conftest import call_tool, tool_names

PATHS = {endpoint.path: key for key, endpoint in ENDPOINTS.items()}

# One realistic call per tool and variant, with the endpoint it must reach.
CALLS = [
    ("spyfu_domain_stats", {"domain": "example.com"}, "domain_stats_latest"),
    ("spyfu_domain_stats", {"domain": "example.com", "past_months": 6}, "domain_stats_latest"),
    ("spyfu_domain_stats", {"domain": "example.com", "month": "2026-03"}, "domain_stats_month"),
    ("spyfu_domain_stats", {"domain": "example.com", "all_history": True}, "domain_stats_all"),
    ("spyfu_bulk_domain_stats", {"domains": ["a.com", "b.com"]}, "domain_stats_bulk"),
    ("spyfu_competitors", {"domain": "example.com"}, "competitors_combined"),
    ("spyfu_competitors", {"domain": "example.com", "kind": "ppc"}, "competitors_ppc"),
    ("spyfu_competitors", {"domain": "example.com", "kind": "seo"}, "competitors_seo"),
    ("spyfu_ppc_keywords", {"domain": "example.com", "sort_by": "SearchVolume"}, "ppc_most_successful"),
    ("spyfu_ppc_keywords", {"domain": "example.com", "kind": "new", "exclude_terms": "brand"}, "ppc_new_keywords"),
    ("spyfu_domain_ads", {"domain": "example.com", "sort_by": "KeywordDifficulty", "descending": False}, "ppc_domain_ads"),
    ("spyfu_ad_history", {"domain": "example.com", "keyword_filter": "roof", "sort_by": "Best"}, "ad_history_domain"),
    ("spyfu_keyword_advertisers", {"keyword": "roof repair"}, "ad_history_keyword"),
    ("spyfu_keyword_advertisers", {"keyword": "roof repair", "with_stats": True}, "ad_history_keyword_stats"),
    ("spyfu_seo_keywords", {"site": "example.com/blog/", "kind": "GainedRanks", "include_terms": "roof"}, "seo_keywords"),
    ("spyfu_outranking_keywords", {"your_domain": "me.com", "competitor": "rival.com"}, "seo_outranking"),
    ("spyfu_top_pages", {"site": "example.com", "kind": "New", "keyword_filter": "roof"}, "seo_top_pages"),
    ("spyfu_serp_analysis", {"keyword": "roof repair", "limit": 10}, "seo_serp_analysis"),
    ("spyfu_live_seo_stats", {"site": "example.com/blog/"}, "seo_live_stats"),
    ("spyfu_keyword_metrics", {"keywords": ["roof repair", "new roof cost"]}, "keyword_info"),
    ("spyfu_keyword_ideas", {"seed": "roof repair"}, "keyword_expansions"),
    ("spyfu_keyword_ideas", {"seed": "roof repair", "kind": "related"}, "keyword_related"),
    ("spyfu_keyword_overlap", {"domains": ["a.com", "b.com"], "exclude_domains": ["me.com"]}, "kombat_ppc"),
    ("spyfu_keyword_overlap", {"domains": ["a.com"], "kind": "seo", "shared_by_all": False}, "kombat_seo"),
    ("spyfu_ranking_history", {"domain": "example.com", "start_month": "2026-01", "end_month": "2026-06", "sort_by": "RankChange"}, "history_domain"),
    ("spyfu_rank_timeline", {"domains": ["a.com", "b.com"], "keywords": ["roof repair"]}, "history_keyword_on_domains"),
    ("spyfu_rank_timeline", {"domains": ["a.com"], "keywords": ["roof repair", "new roof"], "start_month": "2026-01"}, "history_domain_on_keywords"),
]


@pytest.mark.parametrize("tool, arguments, endpoint", CALLS)
def test_every_tool_reaches_its_endpoint_with_only_listed_parameters(fake, build, tool, arguments, endpoint):
    out = call_tool(build(), tool, arguments)
    assert len(fake.requests) == 1
    path, params, _ = fake.requests[0]
    assert PATHS[path] == endpoint
    assert set(params) <= set(ENDPOINTS[endpoint].params)
    assert params["countryCode"] == "US"
    assert out["cost"]["usd_per_1000_rows"] == ENDPOINTS[endpoint].cpm


def test_the_table_above_covers_every_tool_and_every_paid_endpoint(build):
    assert {tool for tool, _, _ in CALLS} | {"spyfu_usage"} == tool_names(build())
    paid = {key for key, endpoint in ENDPOINTS.items() if endpoint.cpm > 0}
    assert {endpoint for _, _, endpoint in CALLS} == paid


def test_rows_default_small_and_are_capped_with_a_note(fake, build):
    mcp = build(SPYFU_MAX_ROWS=50, SPYFU_DEFAULT_ROWS=5)
    call_tool(mcp, "spyfu_seo_keywords", {"site": "example.com"})
    assert fake.calls("seo_keywords")[-1]["pageSize"] == "5"
    out = call_tool(mcp, "spyfu_seo_keywords", {"site": "example.com", "limit": 5000})
    assert fake.calls("seo_keywords")[-1]["pageSize"] == "50"
    assert "lowered from 5000 to 50" in out["notes"][0]
    with pytest.raises(ToolError, match="at least 1"):
        call_tool(mcp, "spyfu_seo_keywords", {"site": "example.com", "limit": 0})


def test_spyfus_own_ceiling_wins_when_it_is_lower(fake, build):
    mcp = build(SPYFU_MAX_ROWS=5000)
    call_tool(mcp, "spyfu_competitors", {"domain": "example.com", "kind": "ppc", "limit": 5000})
    assert fake.calls("competitors_ppc")[0]["pageSize"] == "550"


def test_reply_says_how_to_read_the_next_rows(fake, build):
    out = call_tool(build(), "spyfu_ppc_keywords", {"domain": "example.com", "limit": 10, "start_row": 11})
    assert fake.calls("ppc_most_successful")[0]["startingRow"] == "11"
    assert "rows 11 to 20" in out["notes"][0] and "start_row=21" in out["notes"][0]
    assert out["cost"] == {"rows": 10, "estimated_usd": 0.02, "usd_per_1000_rows": 2.0}


def test_domains_are_cleaned_and_nonsense_is_refused_before_any_call(fake, build):
    mcp = build()
    call_tool(mcp, "spyfu_competitors", {"domain": "https://WWW.Example.com/pricing?x=1", "kind": "ppc"})
    assert fake.calls("competitors_ppc")[0]["domain"] == "example.com"
    for bad in ("", "roof repair", "localhost"):
        with pytest.raises(ToolError, match="is not a domain"):
            call_tool(mcp, "spyfu_competitors", {"domain": bad})
    assert len(fake.requests) == 1


def test_country_default_override_and_validation(fake, build):
    mcp = build(SPYFU_COUNTRY="CA")
    call_tool(mcp, "spyfu_live_seo_stats", {"site": "example.com"})
    call_tool(mcp, "spyfu_live_seo_stats", {"site": "example.com", "country": "gb"})
    assert [p["countryCode"] for p in fake.calls("seo_live_stats")] == ["CA", "UK"]
    with pytest.raises(ToolError, match="not a country SpyFu covers"):
        call_tool(mcp, "spyfu_live_seo_stats", {"site": "example.com", "country": "XX"})


def test_outranking_puts_the_competitor_first_as_spyfu_expects(fake, build):
    call_tool(build(), "spyfu_outranking_keywords",
              {"your_domain": "me.com", "competitor": "rival.com", "kind": "just_surpassed"})
    params = fake.calls("seo_outranking")[0]
    assert (params["query"], params["compareDomain"]) == ("rival.com", "me.com")
    assert params["searchType"] == "TheyJustSurpassedYou"


def test_overlap_always_sends_the_flag_spyfu_requires(fake, build):
    mcp = build()
    call_tool(mcp, "spyfu_keyword_overlap", {"domains": ["a.com", "b.com"], "exclude_domains": ["me.com"]})
    params = fake.calls("kombat_ppc")[0]
    assert params["includeDomainsCsv"] == "a.com,b.com" and params["excludeDomainsCsv"] == "me.com"
    assert params["isIntersection"] == "true"
    call_tool(mcp, "spyfu_keyword_overlap", {"domains": ["a.com", "b.com"], "shared_by_all": False})
    assert fake.calls("kombat_ppc")[1]["isIntersection"] == "false"
    assert "excludeDomainsCsv" not in fake.calls("kombat_ppc")[1]


def test_keyword_ideas_map_to_spyfus_search_types(fake, build):
    mcp = build()
    for kind, expected in [("questions", "Questions"), ("also_buys_ads_for", "AlsoBuysAdsFor"),
                           ("also_ranks_for", "AlsoRanksFor"), ("transactions", "Transactions"),
                           ("phrase_match", "PhraseMatch")]:
        call_tool(mcp, "spyfu_keyword_ideas", {"seed": "roof", "kind": kind})
        assert fake.calls("keyword_expansions")[-1]["keywordSearchType"] == expected


def test_sorting_is_sent_only_when_asked_for(fake, build):
    mcp = build()
    call_tool(mcp, "spyfu_seo_keywords", {"site": "example.com"})
    assert "sortBy" not in fake.calls("seo_keywords")[0]
    call_tool(mcp, "spyfu_seo_keywords", {"site": "example.com", "sort_by": "Rank", "descending": False})
    params = fake.calls("seo_keywords")[1]
    assert (params["sortBy"], params["sortOrder"]) == ("Rank", "Ascending")


def test_lists_are_checked_before_spyfu_is_called(fake, build):
    mcp = build(SPYFU_MAX_ROWS=3)
    with pytest.raises(ToolError, match="At most 3 keywords"):
        call_tool(mcp, "spyfu_keyword_metrics", {"keywords": ["a", "b", "c", "d"]})
    with pytest.raises(ToolError, match="contains a comma"):
        call_tool(mcp, "spyfu_keyword_metrics", {"keywords": ["a, b"]})
    with pytest.raises(ToolError, match="one keyword with several domains"):
        call_tool(mcp, "spyfu_rank_timeline", {"domains": ["a.com", "b.com"], "keywords": ["x", "y"]})
    with pytest.raises(ToolError, match="Use YYYY-MM"):
        call_tool(mcp, "spyfu_ranking_history", {"domain": "example.com", "start_month": "June 2026"})
    assert fake.requests == []


def test_month_is_split_into_year_and_month(fake, build):
    call_tool(build(), "spyfu_domain_stats", {"domain": "example.com", "month": "2026-03"})
    params = fake.calls("domain_stats_month")[0]
    assert (params["year"], params["month"]) == ("2026", "3")


def test_tool_groups_can_be_switched_off(build):
    only = tool_names(build(SPYFU_TOOLS="competitors keywords"))
    assert only == {"spyfu_competitors", "spyfu_keyword_metrics", "spyfu_keyword_ideas", "spyfu_usage"}
    assert len(tool_names(build())) == 18


def test_every_tool_says_it_only_reads(build):
    import asyncio

    for tool in asyncio.run(build().list_tools(run_middleware=False)):
        assert tool.annotations.read_only_hint is True, tool.name
        assert tool.description and len(tool.description) > 60, tool.name


def test_usage_reports_local_totals_even_when_spyfu_cannot_be_read(fake, build):
    from spyfu_mcp.budget import month_key

    mcp = build(budget=20)
    call_tool(mcp, "spyfu_competitors", {"domain": "example.com", "kind": "ppc", "limit": 10})
    fake.replies["/accounts_api/v2/usage/month/" + month_key()] = (500, {})
    out = call_tool(mcp, "spyfu_usage")
    assert out["this_server"]["rows"] == 10 and out["this_server"]["monthly_budget_usd"] == 20
    assert out["this_server"]["estimated_cost_usd"] == 0.002
    assert out["spyfu_account"].startswith("Could not read SpyFu's own figures")
    busy = {"day": 1, "requestCount": 2, "rowsReturned": 9}
    idle = {"day": 1, "requestCount": 0, "rowsReturned": 0}
    fake.replies["/accounts_api/v2/usage/month/2026-01/daily"] = (200, [busy, idle, idle])
    out = call_tool(mcp, "spyfu_usage", {"month": "2026-01", "breakdown": "daily"})
    # SpyFu sends a line for every endpoint on every day; the empty ones are left out.
    assert out["spyfu_account"] == [busy] and "this_server_in_2026-01" in out


def test_bad_settings_stop_the_server_with_a_reason():
    from .conftest import make_settings

    for env, message in [
        ({"SPYFU_TOOLS": "seo nonsense"}, "unknown group"),
        ({"SPYFU_COUNTRY": "XX"}, "is not one of"),
        ({"SPYFU_MAX_ROWS": "lots"}, "must be a number"),
        ({"SPYFU_MONTHLY_BUDGET_USD": "-5"}, "cannot be negative"),
        ({"SPYFU_MCP_AUTH": "password"}, "must be one of"),
    ]:
        with pytest.raises(SystemExit, match=message):
            make_settings(**env)
    assert make_settings().tools == frozenset(config.GROUPS)


# ---- found by running against the real SpyFu API

def test_ranking_history_always_sends_both_ends_of_the_period(fake, build):
    from spyfu_mcp import tools

    mcp = build()
    call_tool(mcp, "spyfu_ranking_history", {"domain": "example.com"})
    sent = fake.calls("history_domain")[-1]
    assert tools.month_shift(sent["startDate"], 11) == sent["endDate"]  # 12 months, ending last month
    assert sent["endDate"] < tools.month_shift(sent["endDate"], 2)

    call_tool(mcp, "spyfu_ranking_history", {"domain": "example.com", "end_month": "2021-03"})
    sent = fake.calls("history_domain")[-1]
    assert (sent["startDate"], sent["endDate"]) == ("2020-10", "2021-03")  # never before SpyFu's first month

    call_tool(mcp, "spyfu_rank_timeline", {"domains": ["a.com"], "keywords": ["x"], "start_month": "2026-01-15"})
    sent = fake.calls("history_keyword_on_domains")[-1]
    assert sent["startDate"] == "2026-01" and sent["endDate"] >= "2026-01"


def test_a_history_period_spyfu_would_refuse_is_stopped_before_it_is_sent(fake, build):
    mcp = build()
    with pytest.raises(ToolError, match="begins in October 2020"):
        call_tool(mcp, "spyfu_ranking_history", {"domain": "example.com", "start_month": "2019-01"})
    with pytest.raises(ToolError, match="is before start_month"):
        call_tool(mcp, "spyfu_ranking_history",
                  {"domain": "example.com", "start_month": "2026-06", "end_month": "2026-01"})
    assert fake.requests == []


def test_month_shift_crosses_year_ends():
    from spyfu_mcp import tools

    assert tools.month_shift("2026-01", -1) == "2025-12"
    assert tools.month_shift("2025-12", 1) == "2026-01"
    assert tools.month_shift("2026-11", -11) == "2025-12"


def test_rank_timeline_says_which_domains_came_back_with_nothing(fake, build):
    path = "/organic_history_api/v2/historic/getHistoricRankingsForKeywordOnDomains"
    fake.replies[path] = (200, {"resultCount": 1, "results": [
        {"domain": "a.com", "keyword": "roof repair", "results": {"202611": 2}}]})
    out = call_tool(build(), "spyfu_rank_timeline", {"domains": ["A.com", "b.com"], "keywords": ["roof repair"]})
    assert out["notes"] == ["SpyFu has no ranking history in this period for: b.com."]


def test_long_lists_inside_rows_are_cut_and_their_full_length_kept(fake, build):
    path = "/keyword_api/v2/related/getKeywordInformation"
    rows = [{"keyword": "roof repair", "distinctCompetitors": [f"site{i}.com" for i in range(40)],
             "ads": [{"id": i} for i in range(40)]}]
    fake.replies[path] = (200, {"resultCount": 1, "results": rows})
    out = call_tool(build(), "spyfu_keyword_metrics", {"keywords": ["roof repair"]})
    row = out["results"][0]
    assert len(row["distinctCompetitors"]) == 15 and row["distinctCompetitorsTotal"] == 40
    assert len(row["ads"]) == 40  # lists of records are data, not trimmed
    assert any("cut to their first 15" in note for note in out["notes"])

    out = call_tool(build(SPYFU_MAX_LIST_ITEMS=0), "spyfu_keyword_metrics", {"keywords": ["roof repair"]})
    assert len(out["results"][0]["distinctCompetitors"]) == 40 and "notes" not in out


def test_a_monthly_row_limit_refuses_a_call_that_could_pass_it(fake, build):
    mcp = build(SPYFU_MONTHLY_ROW_LIMIT=30)
    call_tool(mcp, "spyfu_seo_keywords", {"site": "example.com", "limit": 25})
    assert mcp.ledger.status()["rows_left"] == 5
    with pytest.raises(ToolError, match="could return up to 20 rows, and only 5 of this month's 30"):
        call_tool(mcp, "spyfu_seo_keywords", {"site": "example.com"})
    call_tool(mcp, "spyfu_seo_keywords", {"site": "example.com", "limit": 5})
    with pytest.raises(ToolError, match="allowance of 30 rows is used up"):
        call_tool(mcp, "spyfu_live_seo_stats", {"site": "example.com"})
    assert len(fake.requests) == 2  # the refused calls were never sent
    usage = call_tool(mcp, "spyfu_usage", {})  # the free usage tool still works
    assert usage["this_server"]["monthly_row_limit"] == 30 and usage["this_server"]["rows_left"] == 0


def tool_schema(mcp, name):
    import asyncio

    tools = asyncio.run(mcp.list_tools())
    return next(tool for tool in tools if tool.name == name).parameters


# --- found by live testing in December 2026 ---------------------------------------------------


def test_a_wrong_sort_column_is_refused_before_sending_with_the_valid_names(fake, build):
    mcp = build()
    with pytest.raises(ToolError) as refused:
        call_tool(mcp, "spyfu_seo_keywords", {"site": "example.com", "sort_by": "RankingDifficulty"})
    assert "KeywordDifficulty" in str(refused.value) and "RankingDifficulty" in str(refused.value)
    with pytest.raises(ToolError) as refused:
        call_tool(mcp, "spyfu_keyword_ideas", {"seed": "shoes", "sort_by": "KeywordDifficulty"})
    assert "RankingDifficulty" in str(refused.value)
    assert fake.requests == []


def test_a_sort_column_is_sent_as_spyfu_spells_it(fake, build):
    call_tool(build(), "spyfu_ppc_keywords", {"domain": "example.com", "sort_by": "searchvolume"})
    assert fake.calls("ppc_most_successful")[0]["sortBy"] == "SearchVolume"


def test_domain_ads_offers_only_what_spyfu_honours(build):
    schema = tool_schema(build(), "spyfu_domain_ads")["properties"]
    assert "include_terms" not in schema and "exclude_terms" not in schema
    offered = [v for option in schema["sort_by"]["anyOf"] for v in option.get("enum", [])]
    assert offered == ["SearchVolume", "KeywordDifficulty"]


def test_all_history_keeps_the_latest_months_up_to_the_row_ceiling(fake, build):
    months = [{"searchYear": 2006 + i // 12, "searchMonth": 1 + i % 12} for i in range(30)]
    fake.replies["/domain_stats_api/v2/getAllDomainStats"] = (200, {"resultCount": 1, "results": months})
    out = call_tool(build(SPYFU_MAX_ROWS=10), "spyfu_domain_stats", {"domain": "example.com", "all_history": True})
    assert out["results"] == months[-10:]
    assert "30 months" in " ".join(out["notes"]) and out["cost"]["rows"] == 1


def test_no_content_from_spyfu_is_an_empty_answer_not_an_error(fake, build):
    fake.replies["/serp_api/v2/seo/getSerpAnalysisKeywords"] = (204, None)
    out = call_tool(build(), "spyfu_serp_analysis", {"keyword": "no such phrase"})
    assert out["results"] == [] and out["cost"]["rows"] == 0


def test_a_slow_answer_is_not_asked_for_twice(fake, build):
    import httpx

    def too_slow(params):
        raise httpx.ReadTimeout("slow")

    fake.replies["/cloud_ad_history_api/v2/domain/getDomainAdHistory"] = too_slow
    mcp = build()
    with pytest.raises(ToolError, match="stopped waiting"):
        call_tool(mcp, "spyfu_ad_history", {"domain": "example.com", "limit": 7})
    assert len(fake.requests) == 1
    # SpyFu bills a request it finishes late, so the rows asked for are counted.
    assert call_tool(mcp, "spyfu_usage")["this_server"]["rows"] == 7


def test_an_empty_answer_says_so(fake, build):
    fake.replies["/serp_api/v2/seo/getSeoKeywords"] = (200, {"resultCount": 0, "totalMatchingResults": 0, "results": []})
    out = call_tool(build(), "spyfu_seo_keywords", {"site": "nothing-here.com"})
    assert "returned nothing" in " ".join(out["notes"])


def test_a_month_that_does_not_exist_is_refused_before_sending(fake, build):
    with pytest.raises(ToolError, match="no such month"):
        call_tool(build(), "spyfu_domain_stats", {"domain": "example.com", "month": "2026-13"})
    assert fake.requests == []


def test_a_wrong_argument_is_explained_in_one_line(fake, build):
    with pytest.raises(ToolError) as refused:
        call_tool(build(), "spyfu_competitors", {"domain": "example.com", "start_row": 0})
    text = str(refused.value)
    assert text.startswith("Check the arguments. start_row:") and "errors.pydantic.dev" not in text

