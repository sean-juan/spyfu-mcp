"""Fails when a pinned dependency renames or reshapes something this server relies on.

Run this after changing a version in requirements.in.
"""

import inspect

import pytest


def test_fastmcp_google_sign_in_still_takes_our_settings():
    from fastmcp.server.auth.providers.google import GoogleProvider

    parameters = inspect.signature(GoogleProvider.__init__).parameters
    for name in (
        "client_id", "client_secret", "base_url", "redirect_path", "required_scopes",
        "jwt_signing_key", "client_storage", "cache_ttl_seconds", "extra_authorize_params",
    ):
        assert name in parameters


def test_fastmcp_still_runs_the_way_we_start_it():
    from fastmcp import FastMCP

    assert {"transport", "show_banner"} <= set(inspect.signature(FastMCP.run).parameters)
    assert "path" in inspect.signature(FastMCP.http_app).parameters
    assert {"annotations"} <= set(inspect.signature(FastMCP.tool).parameters)


def test_server_builds_with_real_google_sign_in_and_refuses_callers_who_are_not_signed_in(
    tmp_path, monkeypatch
):
    from cryptography.fernet import Fernet
    from starlette.testclient import TestClient

    from spyfu_mcp import config, server

    monkeypatch.setenv("SPYFU_MCP_AUTH", "google")
    monkeypatch.setenv("SPYFU_MCP_ALLOWED_EMAILS", "owner@example.com")
    monkeypatch.setenv("SPYFU_MCP_PUBLIC_URL", "https://example.test")
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_ID", "id.apps.googleusercontent.com")
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_SECRET", "secret")
    monkeypatch.setenv("SPYFU_MCP_JWT_SIGNING_KEY", "k" * 40)
    monkeypatch.setenv("SPYFU_MCP_STORAGE_KEY", Fernet.generate_key().decode())
    monkeypatch.setenv("SPYFU_MCP_DATA_DIR", str(tmp_path))

    settings = config.load()
    config.check_hosted(settings)
    app = server.build(settings).http_app(path=server.mcp_path(settings))
    paths = {getattr(route, "path", None) for route in app.routes}
    assert {"/mcp", "/health", "/oauth2callback", "/authorize", "/token", "/register"} <= paths

    with TestClient(app, base_url="https://example.test") as client:
        assert client.get("/health").json()["sign_in"] == "google"
        refused = client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        assert refused.status_code == 401  # no sign-in, no tools


def test_google_sign_in_refuses_to_start_half_configured(tmp_path, monkeypatch):
    from spyfu_mcp import config, server

    for name in server.GOOGLE_VARIABLES + ("SPYFU_MCP_PUBLIC_URL", "RAILWAY_PUBLIC_DOMAIN"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("SPYFU_MCP_AUTH", "google")
    monkeypatch.setenv("SPYFU_MCP_ALLOWED_EMAILS", "owner@example.com")
    monkeypatch.setenv("SPYFU_MCP_DATA_DIR", str(tmp_path))
    with pytest.raises(SystemExit, match="Google sign-in needs"):
        server.build(config.load())


def test_setup_command_makes_a_storage_key_the_server_accepts():
    from cryptography.fernet import Fernet

    from spyfu_mcp import configure

    Fernet(configure.fernet_key().encode())  # raises if the key has the wrong shape
