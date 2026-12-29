"""Every SpyFu endpoint this server calls, with its price and the parameters we send.

This is the single list that scripts/check_spec.py compares with SpyFu's own
published API description, so a renamed endpoint or parameter is caught by a
test instead of by a failed call.

Prices are SpyFu's "CPM": US dollars per 1,000 rows returned
(https://developer.spyfu.com/docs/api-pricing, read 2026-12-28). They are used
only to estimate what a call cost. SpyFu's own bill is the truth.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Tuple

# Filters shared by the keyword-list endpoints.
_TERMS = ("includeTerms", "includeAnyTerm", "excludeTerms")
_PAGE = ("pageSize", "startingRow")
_SORT = ("sortBy", "sortOrder")


@dataclass(frozen=True)
class Endpoint:
    path: str  # after https://api.spyfu.com/apis
    cpm: float  # US dollars per 1,000 rows returned
    params: Tuple[str, ...]  # query parameters this server may send
    max_rows: int = 10_000  # SpyFu's own ceiling for pageSize


ENDPOINTS: Dict[str, Endpoint] = {
    # ---- domain statistics
    "domain_stats_latest": Endpoint(
        "/domain_stats_api/v2/getLatestDomainStats", 0.50,
        ("domain", "countryCode", "pastNMonths"),
    ),
    "domain_stats_all": Endpoint(
        "/domain_stats_api/v2/getAllDomainStats", 0.50, ("domain", "countryCode"),
    ),
    "domain_stats_month": Endpoint(
        "/domain_stats_api/v2/getDomainStatsForExactDate", 0.50,
        ("domain", "countryCode", "year", "month"),
    ),
    "domain_stats_bulk": Endpoint(
        "/domain_stats_api/v2/getBulkDomainStats", 0.40,
        ("domains", "countryCode", "showOnlyLatest"),
    ),
    # ---- competitors
    "competitors_ppc": Endpoint(
        "/competitors_api/v2/ppc/getTopCompetitors", 0.20,
        ("domain", "countryCode", *_SORT, *_PAGE), max_rows=550,
    ),
    "competitors_seo": Endpoint(
        "/competitors_api/v2/seo/getTopCompetitors", 0.20,
        ("domain", "countryCode", *_SORT, *_PAGE), max_rows=550,
    ),
    "competitors_combined": Endpoint(
        "/competitors_api/v2/combined/getCombinedTopCompetitors", 0.20,
        ("domain", "countryCode", *_SORT, *_PAGE), max_rows=550,
    ),
    # ---- paid search
    "ppc_most_successful": Endpoint(
        "/keyword_api/v2/ppc/getMostSuccessful", 2.00,
        ("query", "countryCode", *_TERMS, *_SORT, *_PAGE),
    ),
    "ppc_new_keywords": Endpoint(
        "/keyword_api/v2/ppc/getNewKeywords", 2.00,
        ("query", "countryCode", *_TERMS, *_SORT, *_PAGE),
    ),
    "ppc_domain_ads": Endpoint(
        "/serp_api/v2/ppc/getPaidSerps", 2.00,
        ("query", "countryCode", *_TERMS, *_SORT, *_PAGE),
    ),
    "ad_history_domain": Endpoint(
        "/cloud_ad_history_api/v2/domain/getDomainAdHistory", 3.00,
        ("domain", "countryCode", "keywordFilter", "sortBy", *_PAGE),
    ),
    "ad_history_keyword": Endpoint(
        "/cloud_ad_history_api/v2/term/getTermAdHistory", 3.00,
        ("term", "countryCode", *_PAGE),
    ),
    "ad_history_keyword_stats": Endpoint(
        "/cloud_ad_history_api/v2/term/getTermAdHistoryWithStats", 3.00,
        ("term", "countryCode", *_PAGE),
    ),
    # ---- organic search
    "seo_keywords": Endpoint(
        "/serp_api/v2/seo/getSeoKeywords", 0.50,
        ("query", "searchType", "countryCode", "compareDomain", *_TERMS, *_SORT, *_PAGE),
    ),
    "seo_outranking": Endpoint(
        "/serp_api/v2/seo/getOrganicOutrankingKeywords", 2.00,
        ("query", "searchType", "compareDomain", "countryCode", *_TERMS, *_SORT, *_PAGE),
    ),
    "seo_top_pages": Endpoint(
        "/serp_api/v2/seo/getTopPages", 5.00,
        ("query", "searchType", "countryCode", "keywordFilter", *_SORT, *_PAGE),
        max_rows=1_000,
    ),
    "seo_serp_analysis": Endpoint(
        "/serp_api/v2/seo/getSerpAnalysisKeywords", 0.50,
        ("keyword", "countryCode", "pageSize"), max_rows=105,
    ),
    "seo_live_stats": Endpoint(
        "/serp_api/v2/seo/getLiveSeoStats", 1.00, ("query", "countryCode"),
    ),
    # ---- keyword research
    "keyword_info": Endpoint(
        "/keyword_api/v2/related/getKeywordInformation", 0.20, ("keywords", "countryCode"),
    ),
    "keyword_expansions": Endpoint(
        "/keyword_api/v2/related/getKeywordExpansions", 1.00,
        ("query", "keywordSearchType", "countryCode", *_TERMS, *_SORT, *_PAGE),
    ),
    "keyword_related": Endpoint(
        "/keyword_api/v2/related/getRelatedKeywords", 2.50,
        ("query", "countryCode", *_TERMS, *_SORT, *_PAGE),
    ),
    # ---- keyword overlap between domains ("Kombat")
    "kombat_ppc": Endpoint(
        "/keyword_api/v2/kombat/getCompetingPpcKeywords", 1.00,
        ("includeDomainsCsv", "excludeDomainsCsv", "isIntersection", "countryCode",
         *_SORT, *_PAGE),
    ),
    "kombat_seo": Endpoint(
        "/keyword_api/v2/kombat/getCompetingSeoKeywords", 1.00,
        ("includeDomainsCsv", "excludeDomainsCsv", "isIntersection", "countryCode",
         *_SORT, *_PAGE),
    ),
    # ---- ranking history
    "history_domain": Endpoint(
        "/organic_history_api/v2/historic/getHistoricRankingsForDomain", 3.00,
        ("domain", "queryType", "startDate", "endDate", "countryCode", *_TERMS,
         *_SORT, *_PAGE),
    ),
    "history_keyword_on_domains": Endpoint(
        "/organic_history_api/v2/historic/getHistoricRankingsForKeywordOnDomains", 3.00,
        ("keyword", "domains", "startDate", "endDate", "countryCode"),
    ),
    "history_domain_on_keywords": Endpoint(
        "/organic_history_api/v2/historic/getHistoricRankingsForDomainOnKeywords", 3.00,
        ("domain", "keywords", "startDate", "endDate", "countryCode"),
    ),
    # ---- the account's own API usage (not on SpyFu's price list)
    "usage_month": Endpoint("/accounts_api/v2/usage/month/{usageDate}", 0.0, ()),
    "usage_daily": Endpoint("/accounts_api/v2/usage/month/{usageDate}/daily", 0.0, ()),
    "usage_method": Endpoint("/accounts_api/v2/usage/month/{usageDate}/method", 0.0, ()),
}

# The Google versions SpyFu collects data for
# (https://developer.spyfu.com/reference/country-code-enum).
COUNTRIES = (
    "AR", "AT", "AU", "BE", "BR", "CA", "CH", "DE", "DK", "ES", "FR", "IE", "IN", "IT",
    "JP", "MX", "NL", "NO", "NZ", "PL", "PT", "SE", "SG", "TR", "UA", "UK", "US", "ZA",
)
