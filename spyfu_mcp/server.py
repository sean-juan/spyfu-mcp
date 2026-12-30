"""The server: who may use it, the tool groups, /health and the watchdog.

    spyfu-mcp            on this computer only (stdio), for Claude Desktop, Claude Code, Cursor
    spyfu-mcp --http     on the network, locked by a secret address or by Google sign-in

The same commands work as `python -m spyfu_mcp`.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from pathlib import Path
from typing import Dict, Optional

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from fastmcp.server.dependencies import get_access_token
from fastmcp.server.middleware import Middleware, MiddlewareContext
from starlette.responses import JSONResponse

from spyfu_mcp import __version__, api, config, tools
from spyfu_mcp.budget import Ledger

logger = logging.getLogger("spyfu_mcp")

INSTRUCTIONS = """\
SpyFu competitor research for Google search: what a domain spends on ads, the
keywords it buys and ranks for, its ad copy over time, its competitors, and
keyword ideas. Every tool starts with spyfu_ and only reads.

SpyFu bills its owner per row returned, so:
- Ask for the fewest rows that answer the question. The default is small on
  purpose; raise `limit` only when the user needs more.
- Prefer the cheap tools first: spyfu_competitors, spyfu_domain_stats and
  spyfu_keyword_metrics cost a fraction of the ad-history and top-pages tools.
- Every reply has a `cost` field. Before a large pull, say roughly what it
  will cost. spyfu_usage shows what has been spent and what budget is left.

All figures are SpyFu's estimates from the search results it collects, not
measured data from the domain's own accounts. Say so when quoting spend or
click numbers. Give domains as example.com, without https:// or a path.
"""


class AllowedAccounts(Middleware):
    """Refuses every request from a Google account that is not on the list."""

    def __init__(self, allowed) -> None:
        self.allowed = frozenset(a.lower() for a in allowed)

    def _check(self) -> None:
        token = get_access_token()
        email = str(((token.claims if token else None) or {}).get("email") or "").lower()
        if email not in self.allowed:
            logger.error("Refused a request from a Google account that is not allowed")
            raise ToolError(
                "This connector only works for its owner's Google account. "
                "Disconnect and sign in with the right account."
            )

    async def on_call_tool(self, context: MiddlewareContext, call_next):
        self._check()
        return await call_next(context)

    async def on_list_tools(self, context: MiddlewareContext, call_next):
        self._check()
        return await call_next(context)


CALLER_MISTAKES = {"ValidationError", "InvalidArgument", "NotFound"}


class ReportCrashes(Middleware):
    """Logs unexpected tool failures at ERROR so the watchdog reports them.

    FastMCP hands a crash to middleware wrapped in a ToolError whose cause is
    the real exception. A ToolError with no cause is one this server raised on
    purpose, already logged where it happened at the right level.
    """

    async def on_call_tool(self, context: MiddlewareContext, call_next):
        try:
            return await call_next(context)
        except Exception as error:
            cause = error.__cause__ if isinstance(error, ToolError) else error
            if cause is None or isinstance(cause, ToolError):
                raise
            name = getattr(context.message, "name", "tool")
            kind = type(cause).__name__
            if kind in CALLER_MISTAKES:
                logger.warning("%s rejected its input: %s", name, str(cause)[:200])
                plain = plain_mistake(cause)
                if plain:
                    raise ToolError(plain) from None
            else:
                logger.error("%s failed: %s: %s", name, kind, str(cause)[:300])
            raise


def plain_mistake(cause: BaseException) -> str:
    """A wrong argument, said in one line instead of the library's multi-line report."""
    items = None
    for holder in (cause, cause.__cause__):  # the library wraps the detailed error in its own
        try:
            items = holder.errors()  # type: ignore[union-attr]
            break
        except Exception:  # noqa: BLE001
            continue
    if not items:
        return ""
    parts = []
    for item in items:
        where = ".".join(str(piece) for piece in item.get("loc", ())) or "input"
        given = repr(item.get("input"))
        parts.append(f"{where}: {item.get('msg', 'is not valid')} (got {given[:60]})")
    return "Check the arguments. " + "; ".join(parts) if parts else ""


GOOGLE_VARIABLES = (
    "GOOGLE_OAUTH_CLIENT_ID",
    "GOOGLE_OAUTH_CLIENT_SECRET",
    "SPYFU_MCP_JWT_SIGNING_KEY",
    "SPYFU_MCP_STORAGE_KEY",
)


def build_google_auth(settings: config.Settings):
    """Google sign-in, with sign-in state kept encrypted in the data folder."""
    from cryptography.fernet import Fernet
    from fastmcp.server.auth.providers.google import GoogleProvider
    from key_value.aio.stores.filetree import (
        FileTreeStore,
        FileTreeV1CollectionSanitizationStrategy,
        FileTreeV1KeySanitizationStrategy,
    )
    from key_value.aio.wrappers.encryption import FernetEncryptionWrapper

    missing = [name for name in GOOGLE_VARIABLES if not (os.getenv(name) or "").strip()]
    if not settings.public_url:
        missing.append("SPYFU_MCP_PUBLIC_URL")
    if missing:
        raise SystemExit(f"Google sign-in needs these variable(s): {', '.join(missing)}")

    directory = Path(settings.data_dir) / "oauth"
    directory.mkdir(parents=True, exist_ok=True)
    storage = FernetEncryptionWrapper(
        key_value=FileTreeStore(
            data_directory=directory,
            key_sanitization_strategy=FileTreeV1KeySanitizationStrategy(directory),
            collection_sanitization_strategy=FileTreeV1CollectionSanitizationStrategy(directory),
        ),
        fernet=Fernet(os.environ["SPYFU_MCP_STORAGE_KEY"].strip().encode("ascii")),
    )
    return GoogleProvider(
        client_id=os.environ["GOOGLE_OAUTH_CLIENT_ID"].strip(),
        client_secret=os.environ["GOOGLE_OAUTH_CLIENT_SECRET"].strip(),
        base_url=settings.public_url,
        redirect_path="/oauth2callback",
        required_scopes=list(config.GOOGLE_SCOPES),
        jwt_signing_key=os.environ["SPYFU_MCP_JWT_SIGNING_KEY"].strip(),
        client_storage=storage,
        # Checking a token costs two calls to Google; remember the answer briefly.
        cache_ttl_seconds=300,
        extra_authorize_params={"access_type": "offline", "prompt": "select_account consent"},
    )


def build(
    settings: Optional[config.Settings] = None,
    *,
    auth="default",
    ledger: Optional[Ledger] = None,
) -> FastMCP:
    """Create the server. `auth="default"` picks sign-in from the settings."""
    settings = settings or config.load()
    ledger = ledger or Ledger(settings.data_dir, settings.monthly_budget, settings.monthly_rows)
    if auth == "default":
        auth = build_google_auth(settings) if settings.auth == "google" else None
    mcp = FastMCP(name="SpyFu", instructions=INSTRUCTIONS, version=__version__, auth=auth)
    if settings.auth == "google":
        mcp.add_middleware(AllowedAccounts(settings.allowed_emails))
    mcp.add_middleware(ReportCrashes())
    loaded: Dict[str, list] = tools.register(mcp, settings, ledger)
    mcp.loaded_tools = loaded  # for /health and tests
    mcp.ledger = ledger

    @mcp.custom_route("/health", methods=["GET"])
    async def health(request):  # noqa: ARG001
        return JSONResponse(
            {
                "status": "ok",
                "version": __version__,
                "tools": {group: len(names) for group, names in loaded.items()},
                "sign_in": settings.auth,
                # True once both SpyFu values are set. Says nothing about whether
                # SpyFu accepts them; the watchdog checks that.
                "credentials_configured": not api.missing_credentials(),
            }
        )

    return mcp


def mcp_path(settings: config.Settings) -> str:
    """Where the MCP endpoint lives. In secret-url mode the secret is the lock."""
    if settings.auth == "secret-url":
        return f"/{settings.url_secret}/mcp"
    return "/mcp"


def _say(text: str) -> None:
    # stdout belongs to the MCP conversation in local mode; always use stderr.
    print(f"spyfu_mcp: {text}", file=sys.stderr)


def main(argv: Optional[list] = None) -> None:
    parser = argparse.ArgumentParser(
        prog="spyfu-mcp", description="Unofficial MCP server for the SpyFu API."
    )
    parser.add_argument(
        "--http", action="store_true",
        help="serve over the network (needs SPYFU_MCP_AUTH=secret-url or google)",
    )
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=os.getenv("SPYFU_LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        stream=sys.stderr,
    )
    # httpx logs each request line at INFO; keep the log to what matters.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    from spyfu_mcp import alerts, logsafe, monitor

    config.load_settings_file()
    settings = config.load()
    if args.http:
        config.check_hosted(settings)
    logsafe.install(settings.url_secret if settings.auth == "secret-url" else None)

    mcp = build(settings, auth="default" if args.http else None)
    total = sum(len(names) for names in mcp.loaded_tools.values())
    caps = []
    if settings.monthly_budget:
        caps.append(f"${settings.monthly_budget:.2f}/month")
    if settings.monthly_rows:
        caps.append(f"{settings.monthly_rows:,} rows/month")
    budget = " and ".join(caps) or "no cap"
    _say(
        f"{total} tools loaded ({', '.join(sorted(mcp.loaded_tools))}); "
        f"up to {settings.max_rows} rows per call; budget: {budget}"
    )
    missing = api.missing_credentials()
    if missing:
        _say(
            f"NO SpyFu credentials yet (missing {', '.join(missing)}). "
            "Every tool will refuse until spyfu-mcp-setup has been run."
        )
    try:
        if monitor.start(mcp.ledger):
            _say("watchdog running")
        elif args.http and not alerts.is_configured():
            _say(
                "watchdog is OFF (set SPYFU_ALERT_WEBHOOK_URL or the SPYFU_ALERT_SMTP_* "
                "variables). Failures will only appear in the log."
            )
    except Exception:
        logger.exception("Could not start the watchdog")

    if not args.http:
        mcp.run(transport="stdio", show_banner=False)
        return
    _say(f"sign-in: {settings.auth}; listening on port {settings.port}")
    mcp.run(
        transport="http", host="0.0.0.0", port=settings.port,  # noqa: S104
        path=mcp_path(settings), show_banner=False,
    )


if __name__ == "__main__":
    main()
