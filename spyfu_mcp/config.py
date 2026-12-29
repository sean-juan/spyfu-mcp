"""Settings read from the environment. Nothing here holds a secret value."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import FrozenSet, List

from spyfu_mcp.endpoints import COUNTRIES

# Tool groups that can be switched off with SPYFU_TOOLS. The usage tool is
# always loaded: it costs nothing and shows what has been spent.
GROUPS = ("domain", "competitors", "ppc", "seo", "keywords", "overlap", "history")

# How the server decides who may use it.
#   local       runs on your own computer over stdio; no network, no sign-in
#   secret-url  hosted; the address itself contains a long secret
#   google      hosted; sign in with Google, only listed accounts get through
AUTH_MODES = ("local", "secret-url", "google")

# Google sign-in only identifies who is calling. No Google data is read.
GOOGLE_SCOPES = ["openid", "https://www.googleapis.com/auth/userinfo.email"]

SECRET_MIN_LENGTH = 32
_SECRET_PATTERN = re.compile(r"^[A-Za-z0-9_-]+$")


def _words(value: str) -> List[str]:
    return [w.strip().lower() for w in value.replace(",", " ").split() if w.strip()]


def _number(name: str, default: float) -> float:
    raw = (os.getenv(name) or "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        raise SystemExit(f"{name} must be a number, not '{raw}'") from None
    if value < 0:
        raise SystemExit(f"{name} cannot be negative")
    return value


@dataclass(frozen=True)
class Settings:
    tools: FrozenSet[str]
    country: str
    default_rows: int  # rows a tool asks for when the caller gives no limit
    max_rows: int  # most rows one call may ask for
    max_list_items: int  # longest list kept inside one row; 0 keeps everything
    monthly_budget: float  # US dollars; 0 means no cap
    monthly_rows: int  # rows a month; 0 means no cap
    auth: str
    url_secret: str
    allowed_emails: FrozenSet[str]
    public_url: str
    data_dir: str
    port: int


def default_data_dir() -> str:
    return str(Path.home() / ".spyfu-mcp")


def settings_file() -> Path:
    folder = (os.getenv("SPYFU_MCP_DATA_DIR") or "").strip() or default_data_dir()
    return Path(folder) / "settings.env"


def load_settings_file() -> None:
    """Read NAME=value lines saved by spyfu-mcp-setup for local use.

    This lets the SpyFu credentials live in one private file in your home
    folder instead of in an AI app's configuration. Variables already set in
    the environment win.
    """
    try:
        lines = settings_file().read_text(encoding="utf-8").splitlines()
    except (FileNotFoundError, PermissionError):
        return
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        name = name.strip()
        if name and name not in os.environ:
            os.environ[name] = value.strip()


def public_url() -> str:
    """The server's public address. Railway tells us its own; others set it."""
    explicit = (os.getenv("SPYFU_MCP_PUBLIC_URL") or "").strip().rstrip("/")
    if explicit:
        return explicit
    railway = (os.getenv("RAILWAY_PUBLIC_DOMAIN") or "").strip()
    return f"https://{railway}" if railway else ""


def load() -> Settings:
    tools_raw = os.getenv("SPYFU_TOOLS")
    tools = _words(tools_raw) if tools_raw is not None and tools_raw.strip() else list(GROUPS)
    unknown = [t for t in tools if t not in GROUPS]
    if unknown:
        raise SystemExit(f"SPYFU_TOOLS has unknown group(s) {unknown}; choose from {list(GROUPS)}")

    country = (os.getenv("SPYFU_COUNTRY") or "US").strip().upper()
    if country not in COUNTRIES:
        raise SystemExit(f"SPYFU_COUNTRY '{country}' is not one of {', '.join(COUNTRIES)}")

    max_rows = int(_number("SPYFU_MAX_ROWS", 100))
    if max_rows < 1:
        raise SystemExit("SPYFU_MAX_ROWS must be at least 1")
    default_rows = min(int(_number("SPYFU_DEFAULT_ROWS", 20)) or 1, max_rows)

    auth = (os.getenv("SPYFU_MCP_AUTH") or "local").strip().lower()
    if auth not in AUTH_MODES:
        raise SystemExit(f"SPYFU_MCP_AUTH must be one of {', '.join(AUTH_MODES)}, not '{auth}'")

    return Settings(
        tools=frozenset(tools),
        country=country,
        default_rows=default_rows,
        max_rows=max_rows,
        max_list_items=max(0, int(_number("SPYFU_MAX_LIST_ITEMS", 15))),
        monthly_budget=_number("SPYFU_MONTHLY_BUDGET_USD", 0.0),
        monthly_rows=max(0, int(_number("SPYFU_MONTHLY_ROW_LIMIT", 0))),
        auth=auth,
        url_secret=(os.getenv("SPYFU_MCP_URL_SECRET") or "").strip(),
        allowed_emails=frozenset(_words(os.getenv("SPYFU_MCP_ALLOWED_EMAILS", ""))),
        public_url=public_url(),
        data_dir=(os.getenv("SPYFU_MCP_DATA_DIR") or "").strip() or default_data_dir(),
        port=int(os.getenv("PORT") or 8000),
    )


def check_hosted(settings: Settings) -> None:
    """Refuse to put the server on the network without a lock on it."""
    if settings.auth == "local":
        raise SystemExit(
            "Refusing to start a network server that anyone could use. Set SPYFU_MCP_AUTH "
            "to 'secret-url' or 'google' (see README), or run without --http to use it "
            "on this computer only."
        )
    if settings.auth == "secret-url":
        secret = settings.url_secret
        if len(secret) < SECRET_MIN_LENGTH or not _SECRET_PATTERN.match(secret):
            raise SystemExit(
                f"SPYFU_MCP_URL_SECRET must be at least {SECRET_MIN_LENGTH} characters, "
                "using only letters, digits, '-' and '_'. spyfu-mcp-setup makes one for you."
            )
    if settings.auth == "google" and not settings.allowed_emails:
        raise SystemExit(
            "SPYFU_MCP_ALLOWED_EMAILS is empty: refusing to start open to any Google account."
        )
