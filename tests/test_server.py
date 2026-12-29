import logging

import pytest
from fastmcp.exceptions import ToolError
from starlette.testclient import TestClient

from spyfu_mcp import config, logsafe, server
from spyfu_mcp.budget import Ledger

from .conftest import OWNER, call_tool, make_settings

SECRET = "s3cret-" + "x" * 40
LIST_TOOLS = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
INITIALIZE = {
    "jsonrpc": "2.0", "id": 1, "method": "initialize",
    "params": {"protocolVersion": "2025-03-26", "capabilities": {},
               "clientInfo": {"name": "test", "version": "1"}},
}
HEADERS = {"Accept": "application/json, text/event-stream"}


def test_a_network_server_with_no_lock_refuses_to_start():
    with pytest.raises(SystemExit, match="anyone could use"):
        config.check_hosted(make_settings())
    for secret in ("", "short", "has spaces " * 5, "slash/" * 10):
        with pytest.raises(SystemExit, match="at least 32 characters"):
            config.check_hosted(make_settings(SPYFU_MCP_AUTH="secret-url", SPYFU_MCP_URL_SECRET=secret))
    with pytest.raises(SystemExit, match="ALLOWED_EMAILS is empty"):
        config.check_hosted(make_settings(SPYFU_MCP_AUTH="google"))
    config.check_hosted(make_settings(SPYFU_MCP_AUTH="secret-url", SPYFU_MCP_URL_SECRET=SECRET))
    config.check_hosted(make_settings(SPYFU_MCP_AUTH="google", SPYFU_MCP_ALLOWED_EMAILS=OWNER))


def test_secret_url_mode_answers_only_at_the_secret_address(tmp_path):
    settings = make_settings(
        SPYFU_MCP_AUTH="secret-url", SPYFU_MCP_URL_SECRET=SECRET, SPYFU_MCP_DATA_DIR=tmp_path
    )
    mcp = server.build(settings, ledger=Ledger(str(tmp_path)))
    app = mcp.http_app(path=server.mcp_path(settings))
    with TestClient(app) as client:
        for wrong in ("/mcp", "/wrong-secret/mcp", f"/{SECRET[:-1]}/mcp"):
            assert client.post(wrong, json=INITIALIZE, headers=HEADERS).status_code == 404
        ok = client.post(f"/{SECRET}/mcp", json=INITIALIZE, headers=HEADERS)
        assert ok.status_code == 200 and "SpyFu" in ok.text
        health = client.get("/health").json()
        assert health["status"] == "ok" and health["sign_in"] == "secret-url"
        assert health["tools"]["seo"] == 5 and sum(health["tools"].values()) == 18
        assert SECRET not in str(health)


def test_health_says_whether_credentials_are_set_but_never_shows_them(fake, build):
    with TestClient(build().http_app(path="/mcp")) as client:
        body = client.get("/health").text
    assert '"credentials_configured":true' in body and "NOT-A-REAL-KEY" not in body


def test_google_mode_lets_only_listed_accounts_use_tools(fake, tmp_path, signed_in):
    settings = make_settings(
        SPYFU_MCP_AUTH="google", SPYFU_MCP_ALLOWED_EMAILS=f"{OWNER} second@example.com",
        SPYFU_MCP_DATA_DIR=tmp_path,
    )
    mcp = server.build(settings, auth=None, ledger=Ledger(str(tmp_path)))
    assert call_tool(mcp, "spyfu_live_seo_stats", {"site": "example.com"})["cost"]["rows"] == 1
    signed_in("Second@Example.com")
    call_tool(mcp, "spyfu_live_seo_stats", {"site": "example.com"})
    for stranger in ("stranger@example.com", None):
        signed_in(stranger)
        with pytest.raises(ToolError, match="only works for its owner's Google account"):
            call_tool(mcp, "spyfu_live_seo_stats", {"site": "example.com"})
    assert len(fake.requests) == 2


def test_a_crash_inside_a_tool_is_logged_as_an_error(fake, build, monkeypatch, caplog):
    from spyfu_mcp import api

    async def boom(*args, **kwargs):
        raise RuntimeError("kaboom")

    monkeypatch.setattr(api, "call", boom)
    with caplog.at_level(logging.WARNING, logger="spyfu_mcp"), pytest.raises(Exception):
        call_tool(build(), "spyfu_live_seo_stats", {"site": "example.com"})
    assert any(r.levelname == "ERROR" and "kaboom" in r.getMessage() for r in caplog.records)


def test_saved_settings_file_fills_in_only_what_is_missing(tmp_path, monkeypatch):
    (tmp_path / "settings.env").write_text(
        "# comment\nSPYFU_API_ID=from-file\nSPYFU_SECRET_KEY=key-from-file\nSPYFU_COUNTRY = CA\nnot a line\n"
    )
    monkeypatch.setenv("SPYFU_MCP_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("SPYFU_API_ID", "from-environment")
    monkeypatch.delenv("SPYFU_SECRET_KEY", raising=False)
    monkeypatch.delenv("SPYFU_COUNTRY", raising=False)
    config.load_settings_file()
    import os

    assert os.environ["SPYFU_API_ID"] == "from-environment"
    assert os.environ["SPYFU_SECRET_KEY"] == "key-from-file"
    assert os.environ["SPYFU_COUNTRY"] == "CA"
    monkeypatch.delenv("SPYFU_SECRET_KEY")
    monkeypatch.delenv("SPYFU_COUNTRY")


def test_public_address_comes_from_railway_when_not_set(monkeypatch):
    assert make_settings(RAILWAY_PUBLIC_DOMAIN="x.up.railway.app").public_url == "https://x.up.railway.app"
    both = make_settings(RAILWAY_PUBLIC_DOMAIN="x.up.railway.app", SPYFU_MCP_PUBLIC_URL="https://mine.example/")
    assert both.public_url == "https://mine.example"


def test_the_url_secret_never_reaches_a_log(caplog):
    logsafe.install(SECRET)
    try:
        log = logging.getLogger("uvicorn.access")
        with caplog.at_level(logging.INFO):
            log.info('%s - "%s %s HTTP/%s" %d', "1.2.3.4:5", "POST", f"/{SECRET}/mcp", "1.1", 200)
            logging.getLogger("anything").warning(f"Starting server on http://0.0.0.0:8000/{SECRET}/mcp")
            log.info('"GET /oauth2callback?code=4/abc&state=xyz&scope=email HTTP/1.1" 302')
        assert SECRET not in caplog.text
        assert "/[redacted]/mcp" in caplog.text
        assert "code=[redacted]&state=[redacted]&scope=email" in caplog.text
    finally:
        logsafe.install(None)
    assert logsafe.redact(f"/{SECRET}/mcp") == f"/{SECRET}/mcp"  # nothing to hide once cleared


def test_a_wrong_argument_from_the_caller_is_not_an_alert(fake, build, caplog):
    with caplog.at_level(logging.WARNING, logger="spyfu_mcp"), pytest.raises(Exception):
        call_tool(build(), "spyfu_competitors", {"domain": "example.com", "kind": "nonsense"})
    with caplog.at_level(logging.WARNING, logger="spyfu_mcp"), pytest.raises(ToolError):
        call_tool(build(), "spyfu_competitors", {"domain": "not a domain"})
    assert not [r for r in caplog.records if r.name.startswith("spyfu_mcp") and r.levelname == "ERROR"]
    assert fake.requests == []
