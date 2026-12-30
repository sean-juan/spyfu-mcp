"""The tools, in seven groups, plus spyfu_usage which is always loaded.

Every tool only reads. SpyFu bills per row returned, so each tool asks for a
small number of rows unless told otherwise, never more than SPYFU_MAX_ROWS, and
each reply says how many rows it used and roughly what they cost.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Annotated, Any, Dict, List, Literal, Optional, Sequence

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from pydantic import Field

from spyfu_mcp import api, config
from spyfu_mcp.budget import Ledger, month_key
from spyfu_mcp.endpoints import COUNTRIES, ENDPOINTS

READ = {"readOnlyHint": True, "openWorldHint": True}

Country = Annotated[
    Optional[str],
    Field(description="Two-letter country (Google version), e.g. US, UK, CA, AU, DE. "
                      "Leave out for the server's default."),
]
Limit = Annotated[
    Optional[int],
    Field(description="Rows to return. SpyFu bills per row, so ask for only what is needed. "
                      "Leave out for the server's default."),
]
StartRow = Annotated[int, Field(description="First row to return, from 1. Use it to read further.", ge=1)]
IncludeTerms = Annotated[
    Optional[str], Field(description="Only keywords containing these words (comma-separated).")
]
ExcludeTerms = Annotated[
    Optional[str],
    Field(description="Leave out keywords containing these words (comma-separated), e.g. brand names."),
]
SortBy = Annotated[
    Optional[str],
    Field(description="Column to sort by. Common values: SearchVolume, RankingDifficulty "
                      "(KeywordDifficulty on SEO tools), BroadCostPerClick, TotalMonthlyClicks. "
                      "A name SpyFu does not accept is refused with the list of valid ones."),
]
# The sort columns SpyFu accepts, from its API description. Two families that differ in a few names.
KEYWORD_SORTS = (
    "SearchVolume", "LiveSearchVolume", "RankingDifficulty", "TotalMonthlyClicks",
    "PercentMobileSearches", "PercentDesktopSearches", "PercentSearchesNotClicked",
    "PercentPaidClicks", "PercentOrganicClicks", "BroadCostPerClick", "PhraseCostPerClick",
    "ExactCostPerClick", "BroadMonthlyClicks", "PhraseMonthlyClicks", "ExactMonthlyClicks",
    "BroadMonthlyCost", "PhraseMonthlyCost", "ExactMonthlyCost", "PaidCompetitors",
    "RankingHomepages",
)
SEO_SORTS = (
    "SearchVolume", "KeywordDifficulty", "Rank", "RankChange", "SeoClicks", "SeoClicksChange",
    "PercentMobileSearches", "PercentDesktopSearches", "PercentNotClicked", "PercentPaidClicks",
    "PercentOrganicClicks", "BroadCostPerClick", "ExactCostPerClick", "PhraseCostPerClick",
    "BroadMonthlyCost", "ExactMonthlyCost", "PhraseMonthlyCost", "TotalMonthlyClicks",
    "PaidCompetitors", "RankingHomepages",
)


def sort_column(sort_by: str, allowed: Sequence[str]) -> str:
    """The column name as SpyFu spells it, or a refusal that lists the valid names.

    Checked here because SpyFu's own refusal names the bad value but not the good ones.
    """
    wanted = sort_by.strip().lower()
    for name in allowed:
        if name.lower() == wanted:
            return name
    raise ToolError(f"'{sort_by}' is not a column this tool can sort by. Use one of: " + ", ".join(allowed) + ".")
Descending = Annotated[bool, Field(description="Largest first. Set false for smallest first.")]

_DATE = re.compile(r"^\d{4}-\d{2}(-\d{2})?$")


def clean_domain(value: str) -> str:
    """'https://www.Example.com/page' -> 'example.com'."""
    text = str(value or "").strip().lower()
    text = re.sub(r"^[a-z]+://", "", text).split("/")[0].split("?")[0]
    text = text[4:] if text.startswith("www.") else text
    if not text or "." not in text or " " in text:
        raise ToolError(f"'{value}' is not a domain. Use a form like example.com.")
    return text


def clean_list(values: List[str], what: str, most: int) -> List[str]:
    items = [str(v).strip() for v in values or [] if str(v).strip()]
    if not items:
        raise ToolError(f"Give at least one {what}.")
    if len(items) > most:
        raise ToolError(f"At most {most} {what}s in one call on this server; got {len(items)}.")
    for item in items:
        if "," in item:
            raise ToolError(f"'{item}' contains a comma. Give each {what} as its own list item.")
    return items


def clean_month(value: Optional[str], name: str) -> Optional[str]:
    if value is None or not str(value).strip():
        return None
    text = str(value).strip()
    if not _DATE.match(text):
        raise ToolError(f"{name} '{value}' is not a date. Use YYYY-MM, for example 2026-06.")
    if not 1 <= int(text[5:7]) <= 12:
        raise ToolError(f"{name} '{value}' has no such month. Use YYYY-MM, for example 2026-06.")
    return text


HISTORY_BEGINS = "2020-10"  # SpyFu refuses ranking history from before this month


def month_shift(month: str, by: int) -> str:
    """'2026-11' moved by a number of months."""
    index = int(month[:4]) * 12 + int(month[5:7]) - 1 + by
    return f"{index // 12:04d}-{index % 12 + 1:02d}"


def history_period(start_month: Optional[str], end_month: Optional[str]) -> Dict[str, str]:
    """Both ends of a ranking-history period; SpyFu rejects a request without them.

    Left out, the period is the 12 months ending with the last full month.
    """
    end = (clean_month(end_month, "end_month") or "")[:7]
    start = (clean_month(start_month, "start_month") or "")[:7]
    if not end:
        end = month_shift(datetime.now(timezone.utc).strftime("%Y-%m"), -1)
        if start and start > end:
            end = start
    if not start:
        start = max(month_shift(end, -11), HISTORY_BEGINS)
    if start < HISTORY_BEGINS:
        raise ToolError("SpyFu's ranking history begins in October 2020. Use a start_month of 2020-10 or later.")
    if end < start:
        raise ToolError(f"end_month {end} is before start_month {start}.")
    return {"startDate": start, "endDate": end}


def shorten_lists(out: Dict[str, Any], most: int) -> bool:
    """Cut long lists of plain values inside each row, keeping their full length beside them.

    A keyword row can carry 150 competitor domains; twenty such rows would crowd out
    everything else the AI has to read. Returns whether anything was cut.
    """
    cut = False
    if most < 1:
        return cut
    for rows in list(out.values()):
        if not isinstance(rows, list):
            continue
        for row in rows:
            if not isinstance(row, dict):
                continue
            for name, value in list(row.items()):
                if (
                    isinstance(value, list)
                    and len(value) > most
                    and not any(isinstance(item, (dict, list)) for item in value)
                ):
                    row[name + "Total"] = len(value)
                    row[name] = value[:most]
                    cut = True
    return cut


def register(mcp: FastMCP, settings: config.Settings, ledger: Ledger) -> Dict[str, List[str]]:
    """Add the enabled groups' tools to the server. Returns {group: [tool names]}."""

    def country_code(country: Optional[str]) -> str:
        code = (country or settings.country).strip().upper()
        code = "UK" if code == "GB" else code
        if code not in COUNTRIES:
            raise ToolError(f"'{country}' is not a country SpyFu covers. Choose from: {', '.join(COUNTRIES)}.")
        return code

    def row_limit(key: str, limit: Optional[int], notes: List[str]) -> int:
        asked = settings.default_rows if limit is None else int(limit)
        if asked < 1:
            raise ToolError("limit must be at least 1.")
        ceiling = min(settings.max_rows, ENDPOINTS[key].max_rows)
        if asked > ceiling:
            notes.append(
                f"limit was lowered from {asked} to {ceiling}, the most this server returns "
                "in one call. Use start_row to read further."
            )
            return ceiling
        return asked

    async def run(
        key: str,
        params: Dict[str, Any],
        *,
        country: Optional[str] = None,
        limit: Optional[int] = None,
        start_row: Optional[int] = None,
        expected_rows: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Call SpyFu and wrap the reply with its cost and how to read further."""
        endpoint = ENDPOINTS[key]
        notes: List[str] = []
        query = dict(params)
        if "countryCode" in endpoint.params:
            query["countryCode"] = country_code(country)
        rows_asked = expected_rows
        if "pageSize" in endpoint.params:
            rows_asked = row_limit(key, limit, notes)
            query["pageSize"] = rows_asked
        if "startingRow" in endpoint.params and start_row:
            query["startingRow"] = start_row

        reply = await api.call(key, query, ledger=ledger, rows_asked=rows_asked)
        out: Dict[str, Any] = dict(reply.data) if isinstance(reply.data, dict) else {"results": reply.data}
        out["cost"] = {
            "rows": reply.rows,
            "estimated_usd": round(reply.cost, 4),
            "usd_per_1000_rows": reply.price,
        }
        total = out.get("totalMatchingResults")
        first = start_row or 1
        if (
            "startingRow" in endpoint.params
            and isinstance(total, int)
            and reply.rows
            and total >= first + reply.rows
        ):
            notes.append(
                f"{total} rows match; this is rows {first} to {first + reply.rows - 1}. "
                f"Call again with start_row={first + reply.rows} for more."
            )
        if shorten_lists(out, settings.max_list_items):
            notes.append(
                f"Lists inside rows were cut to their first {settings.max_list_items} items; "
                "the field ending in 'Total' gives the full count."
            )
        if out.get("results") == [] and not out.get("resultCount"):
            notes.append(
                "SpyFu returned nothing for this. It may have no data for that domain or keyword "
                "in this country, or the spelling may be off."
            )
        if notes:
            out["notes"] = notes
        return out

    def missing_note(out: Dict[str, Any], field: str, asked: List[str]) -> None:
        """Say which of the domains or keywords asked for came back with nothing."""
        rows = out.get("results")
        got = {str(row.get(field, "")).lower() for row in rows or [] if isinstance(row, dict)}
        absent = [item for item in asked if item.lower() not in got]
        if absent:
            out.setdefault("notes", []).append(
                "SpyFu has no ranking history in this period for: " + ", ".join(absent) + "."
            )

    def sorting(sort_by: Optional[str], descending: bool, allowed: Sequence[str] = ()) -> Dict[str, Any]:
        if not sort_by:
            return {}
        if allowed:
            sort_by = sort_column(sort_by, allowed)
        return {"sortBy": sort_by, "sortOrder": "Descending" if descending else "Ascending"}

    loaded: Dict[str, List[str]] = {}

    # ------------------------------------------------------------------ domain

    if "domain" in settings.tools:

        @mcp.tool(annotations=READ)
        async def spyfu_domain_stats(
            domain: Annotated[str, Field(description="Root domain, e.g. example.com.")],
            past_months: Annotated[
                Optional[int],
                Field(description="How many recent months to return. Leave out for the latest month only.", ge=1, le=240),
            ] = None,
            month: Annotated[
                Optional[str], Field(description="One specific month as YYYY-MM, instead of recent months.")
            ] = None,
            all_history: Annotated[
                bool, Field(description="Return SpyFu's monthly history back to 2006. Billed as one "
                                        "row, but a long reply: the most recent months are kept, up "
                                        "to this server's row ceiling.")
            ] = False,
            country: Country = None,
        ) -> Dict[str, Any]:
            """A domain's size in search: estimated monthly Google Ads budget and paid clicks,
            organic clicks and their value, number of paid and organic keywords, average ranks.

            One row per month. Start here for "how much does X spend on ads" or "how big is X
            in search". About $0.50 per 1,000 rows.
            """
            name = clean_domain(domain)
            if month:
                when = clean_month(month, "month")
                year, number = int(when[:4]), int(when[5:7])
                return await run(
                    "domain_stats_month", {"domain": name, "year": year, "month": number},
                    country=country, expected_rows=1,
                )
            if all_history:
                out = await run("domain_stats_all", {"domain": name}, country=country, expected_rows=250)
                months = out.get("results")
                if isinstance(months, list) and len(months) > settings.max_rows:
                    months.sort(key=lambda row: (row.get("searchYear") or 0, row.get("searchMonth") or 0))
                    out["results"] = months[-settings.max_rows:]
                    out.setdefault("notes", []).append(
                        f"SpyFu has {len(months)} months for this domain; these are the latest "
                        f"{settings.max_rows}. Ask for one earlier month with `month`."
                    )
                return out
            return await run(
                "domain_stats_latest", {"domain": name, "pastNMonths": past_months},
                country=country, expected_rows=past_months or 1,
            )

        @mcp.tool(annotations=READ)
        async def spyfu_bulk_domain_stats(
            domains: Annotated[List[str], Field(description="Root domains, e.g. ['example.com', 'rival.com'].")],
            country: Country = None,
        ) -> Dict[str, Any]:
            """The latest month's search stats for several domains in one call, to compare them
            side by side. Cheaper than calling spyfu_domain_stats once per domain
            (about $0.40 per 1,000 rows).
            """
            names = [clean_domain(d) for d in clean_list(domains, "domain", settings.max_rows)]
            return await run(
                "domain_stats_bulk", {"domains": ",".join(names), "showOnlyLatest": True},
                country=country, expected_rows=len(names),
            )

        loaded["domain"] = ["spyfu_domain_stats", "spyfu_bulk_domain_stats"]

    # ------------------------------------------------------------- competitors

    if "competitors" in settings.tools:

        @mcp.tool(annotations=READ)
        async def spyfu_competitors(
            domain: Annotated[str, Field(description="Root domain, e.g. example.com.")],
            kind: Annotated[
                Literal["ppc", "seo", "combined"],
                Field(description="ppc: rivals in Google Ads. seo: rivals in organic results. "
                                  "combined: both lists plus an overall one."),
            ] = "combined",
            limit: Limit = None,
            start_row: StartRow = 1,
            country: Country = None,
        ) -> Dict[str, Any]:
            """The domains that compete with a domain for the same keywords, ranked by how many
            keywords they share. The cheapest tool here (about $0.20 per 1,000 rows), and the
            usual first step before comparing keywords or ads.
            """
            return await run(
                f"competitors_{kind}", {"domain": clean_domain(domain)},
                country=country, limit=limit, start_row=start_row,
            )

        loaded["competitors"] = ["spyfu_competitors"]

    # --------------------------------------------------------------------- ppc

    if "ppc" in settings.tools:

        @mcp.tool(annotations=READ)
        async def spyfu_ppc_keywords(
            domain: Annotated[str, Field(description="Root domain, e.g. example.com.")],
            kind: Annotated[
                Literal["most_successful", "new"],
                Field(description="most_successful: the paid keywords that have worked best over "
                                  "the past year. new: keywords it has only just started buying."),
            ] = "most_successful",
            include_terms: IncludeTerms = None,
            exclude_terms: ExcludeTerms = None,
            sort_by: SortBy = None,
            descending: Descending = True,
            limit: Limit = None,
            start_row: StartRow = 1,
            country: Country = None,
        ) -> Dict[str, Any]:
            """The keywords a domain buys Google Ads on, with search volume, cost per click and
            clicks for each. About $2.00 per 1,000 rows.
            """
            key = "ppc_most_successful" if kind == "most_successful" else "ppc_new_keywords"
            return await run(
                key,
                {"query": clean_domain(domain), "includeTerms": include_terms,
                 "excludeTerms": exclude_terms, **sorting(sort_by, descending, KEYWORD_SORTS)},
                country=country, limit=limit, start_row=start_row,
            )

        @mcp.tool(annotations=READ)
        async def spyfu_domain_ads(
            domain: Annotated[str, Field(description="Root domain, e.g. example.com.")],
            sort_by: Annotated[
                # SpyFu's description also lists AdPosition, AdCount and DateSearched, and word
                # filters. Live, those three sorts return a server error and the filters are
                # ignored (December 2026), so they are not offered here.
                Optional[Literal["SearchVolume", "KeywordDifficulty"]],
                Field(description="Column to sort by."),
            ] = None,
            descending: Descending = True,
            limit: Limit = None,
            start_row: StartRow = 1,
            country: Country = None,
        ) -> Dict[str, Any]:
            """The ads a domain is running now: one row per keyword with the ad's headline, text,
            position and the date it was seen. For how the ads changed over the years use
            spyfu_ad_history, which can also be narrowed to one keyword. About $2.00 per 1,000 rows.
            """
            return await run(
                "ppc_domain_ads",
                {"query": clean_domain(domain), **sorting(sort_by, descending)},
                country=country, limit=limit, start_row=start_row,
            )

        @mcp.tool(annotations=READ)
        async def spyfu_ad_history(
            domain: Annotated[str, Field(description="The advertiser's root domain, e.g. example.com.")],
            keyword_filter: Annotated[
                Optional[str], Field(description="Only ads shown for keywords containing this text.")
            ] = None,
            sort_by: Annotated[
                Optional[Literal["Best", "Worst", "KeywordAsc", "KeywordDesc", "SearchDateId"]],
                Field(description="Best puts the ads the advertiser kept running longest first."),
            ] = None,
            limit: Limit = None,
            start_row: StartRow = 1,
            country: Country = None,
        ) -> Dict[str, Any]:
            """The ad copy a domain has run over time: headline, text, position, the keywords
            each ad showed for and when. Ads kept for a long time are usually the ones that
            work. About $3.00 per 1,000 rows.

            Slow: often 10 to 60 seconds, and for the largest advertisers SpyFu can take longer
            than this server waits. keyword_filter narrows it to ads shown for one word.
            """
            return await run(
                "ad_history_domain",
                {"domain": clean_domain(domain), "keywordFilter": keyword_filter, "sortBy": sort_by},
                country=country, limit=limit, start_row=start_row,
            )

        @mcp.tool(annotations=READ)
        async def spyfu_keyword_advertisers(
            keyword: Annotated[str, Field(description="One search term, e.g. 'emergency plumber'.")],
            with_stats: Annotated[
                bool, Field(description="Also return each advertiser's search stats, not just the ads.")
            ] = False,
            limit: Limit = None,
            start_row: StartRow = 1,
            country: Country = None,
        ) -> Dict[str, Any]:
            """Who has advertised on a keyword and what their ads said, over time. Use it for
            "who is bidding on X". About $3.00 per 1,000 rows.
            """
            term = str(keyword or "").strip()
            if not term:
                raise ToolError("Give a keyword.")
            key = "ad_history_keyword_stats" if with_stats else "ad_history_keyword"
            return await run(key, {"term": term}, country=country, limit=limit, start_row=start_row)

        loaded["ppc"] = [
            "spyfu_ppc_keywords", "spyfu_domain_ads", "spyfu_ad_history", "spyfu_keyword_advertisers",
        ]

    # --------------------------------------------------------------------- seo

    if "seo" in settings.tools:

        @mcp.tool(annotations=READ)
        async def spyfu_seo_keywords(
            site: Annotated[
                str,
                Field(description="A domain (example.com), subdomain, folder (example.com/blog/) or page address."),
            ],
            kind: Annotated[
                Literal["MostValuable", "NewlyRanked", "GainedRanks", "LostRanks", "GainedClicks",
                        "LostClicks", "JustMadeIt", "JustFellOff"],
                Field(description="MostValuable: keywords bringing the most clicks. NewlyRanked: new "
                                  "in the top 100. GainedRanks/LostRanks and GainedClicks/LostClicks: "
                                  "movers since last month. JustMadeIt/JustFellOff: entered or left page one."),
            ] = "MostValuable",
            include_terms: IncludeTerms = None,
            exclude_terms: ExcludeTerms = None,
            sort_by: SortBy = None,
            descending: Descending = True,
            limit: Limit = None,
            start_row: StartRow = 1,
            country: Country = None,
        ) -> Dict[str, Any]:
            """The keywords a site ranks for in Google's organic results, with rank, rank change,
            search volume, difficulty, clicks and the ranking page. About $0.50 per 1,000 rows.

            One row per ranking page, not per keyword: a keyword the site ranks for with several
            pages comes back several times, so a big site's top rows can be a few keywords.
            Use include_terms or exclude_terms (for example, to drop the brand name) to widen it.
            """
            target = str(site or "").strip()
            if not target:
                raise ToolError("Give a site, e.g. example.com.")
            return await run(
                "seo_keywords",
                {"query": target, "searchType": kind, "includeTerms": include_terms,
                 "excludeTerms": exclude_terms, **sorting(sort_by, descending, SEO_SORTS)},
                country=country, limit=limit, start_row=start_row,
            )

        @mcp.tool(annotations=READ)
        async def spyfu_outranking_keywords(
            your_domain: Annotated[str, Field(description="The domain being outranked, e.g. yoursite.com.")],
            competitor: Annotated[str, Field(description="The domain that ranks higher, e.g. rival.com.")],
            kind: Annotated[
                Literal["currently_outranks", "just_surpassed"],
                Field(description="currently_outranks: every keyword where the competitor is above "
                                  "you now. just_surpassed: where it overtook you recently."),
            ] = "currently_outranks",
            include_terms: IncludeTerms = None,
            exclude_terms: ExcludeTerms = None,
            sort_by: SortBy = None,
            descending: Descending = True,
            limit: Limit = None,
            start_row: StartRow = 1,
            country: Country = None,
        ) -> Dict[str, Any]:
            """Keywords where a competitor ranks above your domain in organic results. In each row
            rank, rankChange and seoClicks are the competitor's; yourRank, yourRankChange and
            yourUrl are yours. About $2.00 per 1,000 rows.
            """
            search = "TheyOutrankYou" if kind == "currently_outranks" else "TheyJustSurpassedYou"
            return await run(
                "seo_outranking",
                {"query": clean_domain(competitor), "compareDomain": clean_domain(your_domain),
                 "searchType": search, "includeTerms": include_terms,
                 "excludeTerms": exclude_terms, **sorting(sort_by, descending, SEO_SORTS)},
                country=country, limit=limit, start_row=start_row,
            )

        @mcp.tool(annotations=READ)
        async def spyfu_top_pages(
            site: Annotated[str, Field(description="A domain, subdomain or folder, e.g. example.com.")],
            kind: Annotated[
                Literal["MostTraffic", "New"],
                Field(description="MostTraffic: pages with the most organic clicks. New: pages that "
                                  "recently started getting traffic."),
            ] = "MostTraffic",
            keyword_filter: Annotated[
                Optional[str], Field(description="Only pages whose top keyword contains this text.")
            ] = None,
            limit: Limit = None,
            start_row: StartRow = 1,
            country: Country = None,
        ) -> Dict[str, Any]:
            """A site's pages that bring in the most organic traffic, each with its estimated
            monthly clicks, number of keywords and top keyword. The most expensive tool here:
            about $5.00 per 1,000 rows, so keep limit small.
            """
            target = str(site or "").strip()
            if not target:
                raise ToolError("Give a site, e.g. example.com.")
            return await run(
                "seo_top_pages",
                {"query": target, "searchType": kind, "keywordFilter": keyword_filter},
                country=country, limit=limit, start_row=start_row,
            )

        @mcp.tool(annotations=READ)
        async def spyfu_serp_analysis(
            keyword: Annotated[str, Field(description="One search term, e.g. 'best crm software'.")],
            limit: Annotated[
                Optional[int],
                Field(description="How many results to return, counted from position 1 (up to 100)."),
            ] = None,
            country: Country = None,
        ) -> Dict[str, Any]:
            """Who ranks for a keyword: the organic results in order, each with its domain, page,
            title and rank change. Updated monthly. About $0.50 per 1,000 rows.
            """
            term = str(keyword or "").strip()
            if not term:
                raise ToolError("Give a keyword.")
            return await run("seo_serp_analysis", {"keyword": term}, country=country, limit=limit)

        @mcp.tool(annotations=READ)
        async def spyfu_live_seo_stats(
            site: Annotated[str, Field(description="A domain, subdomain, folder or page address.")],
            country: Country = None,
        ) -> Dict[str, Any]:
            """Current organic totals for a site or a section of one: number of ranking keywords,
            estimated monthly organic clicks and what those clicks are worth. One row, about
            $0.001. Good for sizing up a blog folder or a single page.
            """
            target = str(site or "").strip()
            if not target:
                raise ToolError("Give a site, e.g. example.com/blog/.")
            return await run("seo_live_stats", {"query": target}, country=country, expected_rows=1)

        loaded["seo"] = [
            "spyfu_seo_keywords", "spyfu_outranking_keywords", "spyfu_top_pages",
            "spyfu_serp_analysis", "spyfu_live_seo_stats",
        ]

    # ---------------------------------------------------------------- keywords

    if "keywords" in settings.tools:

        @mcp.tool(annotations=READ)
        async def spyfu_keyword_metrics(
            keywords: Annotated[
                List[str], Field(description="Exact keywords, e.g. ['roof repair', 'roof replacement cost'].")
            ],
            country: Country = None,
        ) -> Dict[str, Any]:
            """Search volume, ranking difficulty, cost per click, clicks and number of advertisers
            for a list of exact keywords. Use it to check keywords you already have. Cheap:
            about $0.20 per 1,000 keywords.
            """
            items = clean_list(keywords, "keyword", settings.max_rows)
            return await run(
                "keyword_info", {"keywords": ",".join(items)}, country=country, expected_rows=len(items),
            )

        @mcp.tool(annotations=READ)
        async def spyfu_keyword_ideas(
            seed: Annotated[str, Field(description="A starting keyword, e.g. 'standing desk'.")],
            kind: Annotated[
                Literal["phrase_match", "questions", "transactions", "also_buys_ads_for",
                        "also_ranks_for", "related"],
                Field(description="phrase_match: keywords containing the seed. questions: questions "
                                  "people ask. transactions: keywords with buying intent. "
                                  "also_buys_ads_for: what advertisers on the seed also buy. "
                                  "also_ranks_for: what pages ranking for the seed also rank for. "
                                  "related: same theme, different wording (costs 2.5x the others)."),
            ] = "phrase_match",
            include_terms: IncludeTerms = None,
            exclude_terms: ExcludeTerms = None,
            sort_by: SortBy = None,
            descending: Descending = True,
            limit: Limit = None,
            start_row: StartRow = 1,
            country: Country = None,
        ) -> Dict[str, Any]:
            """New keyword ideas from a seed keyword, each with search volume, difficulty, cost per
            click and clicks. About $1.00 per 1,000 rows ($2.50 for kind="related").
            """
            text = str(seed or "").strip()
            if not text:
                raise ToolError("Give a seed keyword.")
            filters = {"includeTerms": include_terms, "excludeTerms": exclude_terms,
                       **sorting(sort_by, descending, KEYWORD_SORTS)}
            if kind == "related":
                return await run(
                    "keyword_related", {"query": text, **filters},
                    country=country, limit=limit, start_row=start_row,
                )
            search = {
                "phrase_match": "PhraseMatch", "questions": "Questions", "transactions": "Transactions",
                "also_buys_ads_for": "AlsoBuysAdsFor", "also_ranks_for": "AlsoRanksFor",
            }[kind]
            return await run(
                "keyword_expansions", {"query": text, "keywordSearchType": search, **filters},
                country=country, limit=limit, start_row=start_row,
            )

        loaded["keywords"] = ["spyfu_keyword_metrics", "spyfu_keyword_ideas"]

    # ----------------------------------------------------------------- overlap

    if "overlap" in settings.tools:

        @mcp.tool(annotations=READ)
        async def spyfu_keyword_overlap(
            domains: Annotated[
                List[str], Field(description="The domains whose keywords to take, e.g. ['rival1.com', 'rival2.com'].")
            ],
            exclude_domains: Annotated[
                Optional[List[str]],
                Field(description="Drop keywords these domains already have, e.g. your own site, "
                                  "to find the gap."),
            ] = None,
            kind: Annotated[
                Literal["ppc", "seo"],
                Field(description="ppc: keywords they buy ads on. seo: keywords they rank for organically."),
            ] = "ppc",
            shared_by_all: Annotated[
                bool,
                Field(description="true: only keywords every listed domain has. false: keywords any of them has."),
            ] = True,
            sort_by: SortBy = None,
            descending: Descending = True,
            limit: Limit = None,
            start_row: StartRow = 1,
            country: Country = None,
        ) -> Dict[str, Any]:
            """Keyword overlap and gaps between domains (SpyFu calls this Kombat). For a gap
            analysis, list competitors in domains and your own site in exclude_domains: the
            result is what they have and you do not. About $1.00 per 1,000 rows.
            """
            included = [clean_domain(d) for d in clean_list(domains, "domain", 10)]
            excluded = [clean_domain(d) for d in (exclude_domains or []) if str(d).strip()]
            return await run(
                f"kombat_{kind}",
                {"includeDomainsCsv": ",".join(included),
                 "excludeDomainsCsv": ",".join(excluded) or None,
                 "isIntersection": shared_by_all, **sorting(sort_by, descending, KEYWORD_SORTS)},
                country=country, limit=limit, start_row=start_row,
            )

        loaded["overlap"] = ["spyfu_keyword_overlap"]

    # ----------------------------------------------------------------- history

    if "history" in settings.tools:

        @mcp.tool(annotations=READ)
        async def spyfu_ranking_history(
            domain: Annotated[str, Field(description="Root domain, e.g. example.com.")],
            kind: Annotated[
                Literal["MostValuable", "GainedRanks", "LostRanks", "GainedClicks", "LostClicks",
                        "NewKeywords", "NoLongerRanks", "MadeTheTop10", "FellFromTop10"],
                Field(description="Which keywords to return, comparing the start and end of the period."),
            ] = "MostValuable",
            start_month: Annotated[
                Optional[str],
                Field(description="Start of the period as YYYY-MM, 2020-10 or later. Leave out for 12 months before end_month."),
            ] = None,
            end_month: Annotated[
                Optional[str], Field(description="End of the period as YYYY-MM. Leave out for the last full month.")
            ] = None,
            include_terms: IncludeTerms = None,
            exclude_terms: ExcludeTerms = None,
            sort_by: Annotated[
                Optional[Literal["ClicksChange", "EndClicks", "StartRank", "EndRank", "RankChange"]],
                Field(description="Column to sort by."),
            ] = None,
            descending: Descending = True,
            limit: Limit = None,
            start_row: StartRow = 1,
            country: Country = None,
        ) -> Dict[str, Any]:
            """How a domain's organic rankings changed between two months: which keywords it
            gained, lost, or moved on, with rank and clicks at the start and end. Use it to see
            what a site did over a period, or what an update cost it. About $3.00 per 1,000 rows.
            """
            return await run(
                "history_domain",
                {"domain": clean_domain(domain), "queryType": kind,
                 **history_period(start_month, end_month),
                 "includeTerms": include_terms, "excludeTerms": exclude_terms,
                 **sorting(sort_by, descending)},
                country=country, limit=limit, start_row=start_row,
            )

        @mcp.tool(annotations=READ)
        async def spyfu_rank_timeline(
            domains: Annotated[List[str], Field(description="One or more root domains.")],
            keywords: Annotated[List[str], Field(description="One or more exact keywords.")],
            start_month: Annotated[
                Optional[str],
                Field(description="Start of the period as YYYY-MM, 2020-10 or later. Leave out for 12 months before end_month."),
            ] = None,
            end_month: Annotated[
                Optional[str], Field(description="End of the period as YYYY-MM. Leave out for the last full month.")
            ] = None,
            country: Country = None,
        ) -> Dict[str, Any]:
            """Month-by-month organic rank for chosen keywords and domains. Give one keyword with
            several domains to compare sites on it, or one domain with several keywords to
            track that site. About $3.00 per 1,000 rows; one row per keyword and domain.
            """
            sites = [clean_domain(d) for d in clean_list(domains, "domain", 20)]
            terms = clean_list(keywords, "keyword", 50)
            if len(terms) > 1 and len(sites) > 1:
                raise ToolError(
                    "Give either one keyword with several domains, or one domain with several "
                    "keywords. For several of both, call this once per keyword."
                )
            dates = history_period(start_month, end_month)
            if len(terms) == 1:
                out = await run(
                    "history_keyword_on_domains",
                    {"keyword": terms[0], "domains": ",".join(sites), **dates},
                    country=country, expected_rows=len(sites),
                )
                missing_note(out, "domain", sites)
                return out
            out = await run(
                "history_domain_on_keywords",
                {"domain": sites[0], "keywords": ",".join(terms), **dates},
                country=country, expected_rows=len(terms),
            )
            missing_note(out, "keyword", terms)
            return out

        loaded["history"] = ["spyfu_ranking_history", "spyfu_rank_timeline"]

    # ------------------------------------------------------------ always there

    @mcp.tool(annotations=READ)
    async def spyfu_usage(
        month: Annotated[
            Optional[str], Field(description="Month as YYYY-MM. Leave out for the current month.")
        ] = None,
        breakdown: Annotated[
            Literal["summary", "daily", "by_method"],
            Field(description="summary: the month's totals. daily: per day. by_method: per SpyFu endpoint."),
        ] = "summary",
    ) -> Dict[str, Any]:
        """What the SpyFu API has cost: this server's own running total and monthly budget, and
        the figures SpyFu reports for the whole account. Free to call. Check it before a large
        pull, or when asked how much has been spent.
        """
        when = clean_month(month, "month") or month_key()
        when = when[:7]
        key = {"summary": "usage_month", "daily": "usage_daily", "by_method": "usage_method"}[breakdown]
        out: Dict[str, Any] = {
            "this_server": {**ledger.status(), "max_rows_per_call": settings.max_rows},
        }
        if when != month_key():
            out["this_server_in_" + when] = ledger.month(when)
        try:
            reply = await api.call(key, {}, path_values={"usageDate": when})
            figures = reply.data
            if isinstance(figures, list):
                # The daily report has a line for every endpoint on every day, mostly zeros.
                figures = [line for line in figures
                           if not isinstance(line, dict) or line.get("requestCount") or line.get("rowsReturned")]
            out["spyfu_account"] = figures
        except ToolError as error:
            out["spyfu_account"] = f"Could not read SpyFu's own figures: {error}"
        out["note"] = (
            "this_server counts only calls made through this server and is an estimate from "
            "SpyFu's published prices. spyfu_account is what SpyFu reports for the whole "
            "account, including other tools that use the same key."
        )
        return out

    loaded["usage"] = ["spyfu_usage"]
    return loaded
