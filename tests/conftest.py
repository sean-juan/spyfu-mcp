import asyncio
import base64
import os

import httpx
import pytest
from fastmcp.server.auth import AccessToken

from spyfu_mcp import api, config, server
from spyfu_mcp.budget import Ledger
from spyfu_mcp.endpoints import ENDPOINTS

OWNER = "owner@example.com"
API_ID = "00000000-0000-0000-0000-000000000000"
SECRET_KEY = "NOT-A-REAL-KEY"
BASIC = "Basic " + base64.b64encode(f"{API_ID}:{SECRET_KEY}".encode()).decode()

SETTING_NAMES = (
    "SPYFU_TOOLS", "SPYFU_COUNTRY", "SPYFU_MAX_ROWS", "SPYFU_DEFAULT_ROWS", "SPYFU_MAX_LIST_ITEMS",
    "SPYFU_MONTHLY_BUDGET_USD", "SPYFU_MONTHLY_ROW_LIMIT", "SPYFU_MCP_AUTH", "SPYFU_MCP_URL_SECRET",
    "SPYFU_MCP_ALLOWED_EMAILS", "SPYFU_MCP_PUBLIC_URL", "SPYFU_MCP_DATA_DIR",
    "RAILWAY_PUBLIC_DOMAIN", "PORT",
)


def make_settings(**env):
    """Settings from the given variables only, whatever the machine has set."""
    old = {name: os.environ.pop(name, None) for name in SETTING_NAMES}
    os.environ.update({name: str(value) for name, value in env.items()})
    try:
        return config.load()
    finally:
        for name in SETTING_NAMES:
            os.environ.pop(name, None)
            if old[name] is not None:
                os.environ[name] = old[name]


def tool_names(mcp):
    return {t.name for t in asyncio.run(mcp.list_tools(run_middleware=False))}


def call_tool(mcp, name, arguments=None):
    """Call a tool through the server (middleware included) and return its data."""
    result = asyncio.run(mcp.call_tool(name, arguments or {}))
    return result.structured_content if hasattr(result, "structured_content") else result


class FakeSpyFu:
    """Stands in for the SpyFu API. Records every request it gets."""

    def __init__(self):
        self.requests = []  # (path, query parameters, authorization header)
        self.replies = {}  # path -> (status, json) or callable(params) -> (status, json)
        self.queue = []  # replies to use first, whatever the path: (status, json, headers)

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.replace("/apis", "", 1)
        params = dict(request.url.params)
        self.requests.append((path, params, request.headers.get("authorization")))
        if request.headers.get("authorization") != BASIC:
            return httpx.Response(401, json={"AuthenticationFailed": [], "StatusCode": 401})
        if self.queue:
            status, body, headers = self.queue.pop(0)
            return httpx.Response(status, json=body, headers=headers)
        reply = self.replies.get(path)
        if callable(reply):
            reply = reply(params)
        if reply is None:
            size = int(params.get("pageSize", 1))
            rows = [{"keyword": f"kw {i}"} for i in range(size)]
            reply = (200, {"resultCount": size, "totalMatchingResults": 1000, "results": rows})
        status, body = reply
        return httpx.Response(status, json=body)

    def calls(self, key):
        """Query parameters of every request made to one endpoint."""
        return [params for path, params, _ in self.requests if path == ENDPOINTS[key].path]

    @property
    def paths(self):
        return [path for path, _, _ in self.requests]


@pytest.fixture
def fake(monkeypatch):
    """A fake SpyFu API with working credentials configured."""
    spyfu = FakeSpyFu()
    monkeypatch.setenv(api.ID_ENV, API_ID)
    monkeypatch.setenv(api.KEY_ENV, SECRET_KEY)
    monkeypatch.setattr(api, "_async_transport", httpx.MockTransport(spyfu.handler))
    monkeypatch.setattr(api, "_transport", httpx.MockTransport(spyfu.handler))
    monkeypatch.setattr(api, "_checked_at", 0.0)

    async def no_wait(seconds):  # retries should not slow the tests down
        spyfu.waits = getattr(spyfu, "waits", []) + [seconds]

    monkeypatch.setattr(api.asyncio, "sleep", no_wait)
    return spyfu


@pytest.fixture
def build(tmp_path):
    """Build a server with no sign-in and its spend total in a temporary folder."""

    def make(budget=0, **env):
        settings = make_settings(SPYFU_MCP_DATA_DIR=tmp_path, SPYFU_MONTHLY_BUDGET_USD=budget, **env)
        return server.build(settings, auth=None, ledger=Ledger(str(tmp_path), settings.monthly_budget, settings.monthly_rows))

    return make


@pytest.fixture
def signed_in(monkeypatch):
    """Pretend a Google account is signed in. Returns a setter for the email."""
    state = {"email": OWNER}

    def fake_token():
        if state["email"] is None:
            return None
        return AccessToken(
            token="user-google-token", client_id="client", scopes=[],
            claims={"email": state["email"]},
        )

    monkeypatch.setattr(server, "get_access_token", fake_token)

    def set_email(email):
        state["email"] = email

    return set_email
