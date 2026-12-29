"""The setup command: it must test the credentials first and never echo them."""

import io
import sys
import urllib.error

import pytest

from spyfu_mcp import configure

API_ID, KEY = "0000-id", "NOT-A-REAL-KEY"


@pytest.fixture
def answers(monkeypatch, tmp_path):
    """Type the API ID and key at the prompts; SpyFu accepts them unless told otherwise."""
    state = {"status": 200, "requests": []}

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return b"{}"

    def urlopen(request, timeout=0):
        state["requests"].append(request)
        if state["status"] != 200:
            raise urllib.error.HTTPError(request.full_url, state["status"], "no", {}, io.BytesIO(b""))
        return Response()

    monkeypatch.setattr(configure.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr("builtins.input", lambda prompt="": API_ID)
    monkeypatch.setattr(configure.getpass, "getpass", lambda prompt="": KEY)
    monkeypatch.setenv("SPYFU_MCP_DATA_DIR", str(tmp_path / "home"))
    monkeypatch.chdir(tmp_path)
    return state


def run(monkeypatch, *args):
    monkeypatch.setattr(sys, "argv", ["spyfu-mcp-setup", *args])
    configure.main()


def test_local_setup_saves_a_private_file_and_prints_no_secret(answers, monkeypatch, tmp_path, capsys):
    run(monkeypatch, "--target", "local", "--budget", "20", "--country", "ca", "--tools", "seo,ppc")
    saved = (tmp_path / "home" / "settings.env").read_text()
    assert f"SPYFU_API_ID={API_ID}" in saved and f"SPYFU_SECRET_KEY={KEY}" in saved
    assert "SPYFU_MONTHLY_BUDGET_USD=20" in saved and "SPYFU_COUNTRY=CA" in saved
    assert "SPYFU_TOOLS=seo ppc" in saved
    assert KEY not in capsys.readouterr().out
    request = answers["requests"][0]
    assert request.get_header("Authorization").startswith("Basic ")
    assert KEY not in request.full_url and "accounts_api/v2/usage/month/" in request.full_url


def test_refused_credentials_save_nothing(answers, monkeypatch, tmp_path, capsys):
    answers["status"] = 401
    with pytest.raises(SystemExit, match="Nothing was saved"):
        run(monkeypatch, "--target", "local")
    assert not (tmp_path / "home").exists()
    assert "Pro + AI or Team/Agency" in capsys.readouterr().out


def test_check_only_saves_nothing(answers, monkeypatch, tmp_path):
    run(monkeypatch, "--check-only")
    assert not (tmp_path / "home").exists() and not (tmp_path / ".env").exists()


def test_env_file_for_a_hosted_server_gets_a_long_secret_address(answers, monkeypatch, tmp_path, capsys):
    from spyfu_mcp import config

    from .conftest import make_settings

    run(monkeypatch, "--target", "env-file", "--max-rows", "50")
    values = dict(
        line.split("=", 1) for line in (tmp_path / ".env").read_text().splitlines()
        if "=" in line and not line.startswith("#")
    )
    assert values["SPYFU_MCP_AUTH"] == "secret-url" and values["SPYFU_MAX_ROWS"] == "50"
    settings = make_settings(**{k: v for k, v in values.items() if k.startswith("SPYFU_MCP_")})
    config.check_hosted(settings)  # the generated secret is one the server accepts
    out = capsys.readouterr().out
    assert f"/{values['SPYFU_MCP_URL_SECRET']}/mcp" in out and KEY not in out


def test_google_sign_in_needs_the_allowed_accounts_up_front(answers, monkeypatch):
    with pytest.raises(SystemExit):
        run(monkeypatch, "--target", "env-file", "--auth", "google")
    assert answers["requests"] == []  # stopped before asking for anything


def test_unknown_tool_group_is_refused(answers, monkeypatch):
    with pytest.raises(SystemExit):
        run(monkeypatch, "--target", "local", "--tools", "seo nonsense")


def test_railway_gets_secrets_on_standard_input_never_on_a_command_line(answers, monkeypatch, capsys):
    calls = []

    class Done:
        returncode, stderr = 0, ""
        stdout = '{"SPYFU_MCP_URL_SECRET": "kept-from-last-time-0123456789abcdef"}'

    def fake_railway(*args, capture=False, stdin=None):
        calls.append((args, stdin))
        return Done()

    monkeypatch.setattr(configure, "railway", fake_railway)
    run(monkeypatch, "--target", "railway", "--budget", "40")

    on_command_lines = " ".join(" ".join(args) for args, _ in calls)
    assert KEY not in on_command_lines and "kept-from-last-time" not in on_command_lines
    sent = {args[2]: stdin for args, stdin in calls if "--stdin" in args}
    assert sent == {"SPYFU_SECRET_KEY": KEY, "SPYFU_MCP_URL_SECRET": "kept-from-last-time-0123456789abcdef"}
    assert all("--skip-deploys" in args for args, stdin in calls if stdin is not None)
    last = calls[-1][0]
    assert "PORT=8000" in last and "SPYFU_MONTHLY_BUDGET_USD=40" in last and "--skip-deploys" not in last
    out = capsys.readouterr().out
    assert "Saved on the 'spyfu-mcp' Railway service" in out and KEY not in out
    assert "/kept-from-last-time-0123456789abcdef/mcp" in out  # the address does not change on a re-run
