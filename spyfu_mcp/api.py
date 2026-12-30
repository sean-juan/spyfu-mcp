"""Calls to the SpyFu API.

Sign-in is HTTP Basic with the account's API ID and Secret Key, sent in a
header. The key is never put in a request address, so it cannot end up in a
log. Both values are read from the environment at call time.

Every call goes through `call()`, which checks the monthly budget, retries
when SpyFu says "slow down", turns failures into messages a person can act on,
and adds what the call cost to the running total.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from typing import Any, Dict, List, NamedTuple, Optional, Tuple

import httpx
from fastmcp.exceptions import ToolError

from spyfu_mcp.budget import Ledger
from spyfu_mcp.endpoints import ENDPOINTS, Endpoint

logger = logging.getLogger("spyfu_mcp.api")

BASE_URL = "https://api.spyfu.com/apis"
TIMEOUT = 90.0  # ad history and top pages can take 40 seconds or more for a large site
MAX_ATTEMPTS = 3
MAX_WAIT_SECONDS = 5.0
USER_AGENT = "spyfu-mcp (unofficial MCP server)"

ID_ENV = "SPYFU_API_ID"
KEY_ENV = "SPYFU_SECRET_KEY"

# Tests replace this with a fake SpyFu.
_transport: Optional[httpx.BaseTransport] = None
_async_transport: Optional[httpx.AsyncBaseTransport] = None



class Reply(NamedTuple):
    data: Any  # SpyFu's JSON, unchanged
    rows: int  # rows SpyFu bills for
    cost: float  # estimated US dollars
    price: float  # US dollars per 1,000 rows for this endpoint


_checked_at = 0.0
_checked_result: Tuple[bool, str] = (True, "not checked yet")


def missing_credentials() -> List[str]:
    return [name for name in (ID_ENV, KEY_ENV) if not (os.getenv(name) or "").strip()]


def _auth() -> httpx.BasicAuth:
    missing = missing_credentials()
    if missing:
        raise ToolError(
            f"This server has no SpyFu API credentials yet (missing {', '.join(missing)}). "
            "The owner needs to run spyfu-mcp-setup. Both values are on "
            "https://www.spyfu.com/account/api."
        )
    return httpx.BasicAuth(os.environ[ID_ENV].strip(), os.environ[KEY_ENV].strip())


def _message(response: httpx.Response) -> str:
    """The most useful sentence in an error reply from SpyFu."""
    try:
        body = response.json()
    except ValueError:
        return response.text.strip()[:300]
    if isinstance(body, dict):
        # A validation failure names what was wrong under "errors"; its "title" only
        # says that something was.
        errors = body.get("errors")
        if isinstance(errors, dict) and errors:
            reasons: list = []
            for found in errors.values():
                for reason in found if isinstance(found, list) else [found]:
                    if str(reason) not in reasons:
                        reasons.append(str(reason))
            return "; ".join(reasons)[:300]
        for key in ("message", "Message", "detail", "title", "error", "Error"):
            value = body.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()[:300]
        if errors:
            return str(errors)[:300]
    return str(body)[:300]


def _wait(response: httpx.Response, attempt: int) -> float:
    try:
        asked = float(response.headers.get("Retry-After", ""))
    except ValueError:
        asked = float(attempt)
    return max(0.5, min(asked, MAX_WAIT_SECONDS))


def count_rows(data: Any) -> int:
    """Rows SpyFu will bill for this reply, as best the reply shows."""
    if isinstance(data, list):
        return len(data)
    if isinstance(data, dict):
        # SpyFu bills the reply's resultCount, whatever else the reply carries: its own
        # usage report counts one row for two months of a domain's stats, and two for a
        # keyword's two advertisers alongside 34 top ads.
        count = data.get("resultCount")
        if isinstance(count, int) and count >= 0:
            return count
        results = data.get("results")
        if isinstance(results, list):
            return len(results)
        return 1
    return 0


def _fail(endpoint: Endpoint, response: httpx.Response) -> ToolError:
    status, detail = response.status_code, _message(response)
    name = endpoint.path.rsplit("/", 1)[-1]
    if status == 401:
        logger.error("SpyFu refused the API credentials (401) on %s", name)
        return ToolError(
            "SpyFu refused this server's API credentials. Either the API ID or Secret Key "
            "is wrong, or the SpyFu plan no longer includes API access. The owner should "
            "check https://www.spyfu.com/account/api and run spyfu-mcp-setup again."
        )
    if status == 403:
        logger.error("SpyFu denied access (403) on %s: %s", name, detail)
        return ToolError(f"SpyFu denied access to {name}: {detail or 'no reason given'}")
    if status == 429:
        logger.error("SpyFu rate limit still hit after %s tries on %s", MAX_ATTEMPTS, name)
        return ToolError("SpyFu is rate-limiting this server. Wait a few seconds and try again.")
    if status >= 500:
        logger.error("SpyFu had an error (%s) on %s: %s", status, name, detail)
        return ToolError(
            f"SpyFu had a problem on its side ({status}). Try again in a minute. If the same "
            "request keeps failing, SpyFu may have no data for that domain or keyword, or may "
            "not support that combination of options."
        )
    # 400, 404 and the like: something in the request. The caller can fix it.
    logger.warning("SpyFu rejected a %s request (%s): %s", name, status, detail)
    return ToolError(f"SpyFu rejected the request ({status}): {detail or 'no reason given'}")


async def call(
    key: str,
    params: Optional[Dict[str, Any]] = None,
    *,
    ledger: Optional[Ledger] = None,
    rows_asked: Optional[int] = None,
    path_values: Optional[Dict[str, str]] = None,
) -> Reply:
    """Call one SpyFu endpoint and return its JSON reply with what it cost."""
    endpoint = ENDPOINTS[key]
    query: Dict[str, Any] = {}
    for name, value in (params or {}).items():
        if value is None or value == "":
            continue
        if name not in endpoint.params:
            raise KeyError(f"{key}: '{name}' is not in this endpoint's parameter list")
        query[name] = str(value).lower() if isinstance(value, bool) else value

    if ledger is not None and endpoint.cpm > 0:
        worst_case = (rows_asked or 1) * endpoint.cpm / 1000.0
        refusal = ledger.refusal(worst_case, rows_asked or 1)
        if refusal:
            logger.warning("Refused a %s call: monthly budget", key)
            raise ToolError(refusal)

    auth = _auth()
    url = BASE_URL + endpoint.path.format(**(path_values or {}))
    response: Optional[httpx.Response] = None
    async with httpx.AsyncClient(
        auth=auth, timeout=TIMEOUT, transport=_async_transport,
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
    ) as client:
        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                response = await client.get(url, params=query)
            except httpx.ReadTimeout:
                # Not tried again: SpyFu may already be counting this request, and a second
                # one would be counted too.
                logger.error("SpyFu did not answer %s within %s seconds", key, int(TIMEOUT))
                if ledger is not None and endpoint.cpm > 0:
                    # SpyFu's usage report shows it bills these (seen December 2026), so count
                    # what was asked for. Over-counting keeps the monthly caps on the safe side.
                    asked = rows_asked or 1
                    ledger.record(asked, asked * endpoint.cpm / 1000.0)
                raise ToolError(
                    f"SpyFu took longer than {int(TIMEOUT)} seconds to answer, so this server "
                    "stopped waiting. SpyFu still bills a request it finishes late, so the rows "
                    "asked for were added to this server's total. This report can be slow for a "
                    "large site: try a smaller limit or a narrower filter."
                ) from None
            except httpx.HTTPError as error:
                if attempt < MAX_ATTEMPTS:
                    await asyncio.sleep(attempt)
                    continue
                logger.error("Could not reach SpyFu on %s: %s", key, type(error).__name__)
                raise ToolError(
                    f"Could not reach SpyFu ({type(error).__name__}). Try again in a minute."
                ) from None
            if response.status_code == 429 or response.status_code >= 500:
                if attempt < MAX_ATTEMPTS:
                    await asyncio.sleep(_wait(response, attempt))
                    continue
            break

    assert response is not None
    if response.status_code == 204:
        # SpyFu's way of saying "nothing found" on some endpoints. Not a failure.
        return Reply({"resultCount": 0, "results": []}, 0, 0.0, endpoint.cpm)
    if response.status_code != 200:
        raise _fail(endpoint, response)
    try:
        data = response.json()
    except ValueError:
        logger.error("SpyFu sent a reply that is not JSON on %s", key)
        raise ToolError("SpyFu sent a reply this server could not read. Try again.") from None

    rows = count_rows(data)
    cost = rows * endpoint.cpm / 1000.0
    if ledger is not None and endpoint.cpm > 0:
        ledger.record(rows, cost)
    return Reply(data, rows, cost, endpoint.cpm)


def check(force: bool = False) -> Tuple[bool, str]:
    """Does SpyFu still accept the credentials? Asked at most once an hour."""
    global _checked_at, _checked_result
    if not force and time.time() - _checked_at < 3600:
        return _checked_result
    result = check_credentials(
        (os.getenv(ID_ENV) or "").strip(), (os.getenv(KEY_ENV) or "").strip()
    )
    _checked_at, _checked_result = time.time(), result
    return result


def check_credentials(api_id: str, secret_key: str) -> Tuple[bool, str]:
    """Try the credentials on SpyFu's usage endpoint, which returns no billed rows."""
    if not api_id or not secret_key:
        return False, "the API ID or Secret Key is not set"
    month = time.strftime("%Y-%m", time.gmtime())
    url = BASE_URL + ENDPOINTS["usage_month"].path.format(usageDate=month)
    try:
        with httpx.Client(
            auth=httpx.BasicAuth(api_id, secret_key), timeout=30, transport=_transport,
            headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
        ) as client:
            response = client.get(url)
    except httpx.HTTPError as error:
        return False, f"could not reach SpyFu ({type(error).__name__})"
    if response.status_code == 200:
        return True, "ok"
    if response.status_code == 401:
        return False, "SpyFu refused the API ID and Secret Key (401)"
    return False, f"SpyFu answered {response.status_code}: {_message(response)[:150]}"
