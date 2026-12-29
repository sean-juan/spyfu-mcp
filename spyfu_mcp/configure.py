"""Check your SpyFu API credentials and save the server's settings.

Run it yourself, in your own terminal, so your keys never pass through a chat:

    spyfu-mcp-setup --target local       # use it on this computer
    spyfu-mcp-setup --target railway     # host it on Railway
    spyfu-mcp-setup --target env-file    # write a .env for any Docker host
    spyfu-mcp-setup --check-only         # test the credentials, save nothing

From a copy of the repository, `python scripts/configure.py` is the same command.

It asks for your SpyFu API ID and Secret Key (the key is not shown as you
type), tries them on SpyFu, and only saves anything if SpyFu accepts them.
Both values are on https://www.spyfu.com/account/api.

Options (all have sensible defaults):

    --auth secret-url|google   how a hosted server is locked (default secret-url)
    --budget 20                most to spend through this server per month, in US dollars
    --row-limit 10000          most rows a month, for plans with a monthly allowance of rows
    --max-rows 100             most rows one call may return
    --country US               default country
    --tools "domain ppc seo"   tool groups to load (default: all)
    --allowed-emails a@b.com   Google accounts allowed in (google sign-in only)
    --service spyfu-mcp        Railway service name
    --webhook                  also ask for a Slack/Discord webhook address for alerts

This file uses only Python's standard library.
"""

from __future__ import annotations

import argparse
import base64
import getpass
import json
import os
import secrets
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Dict, Optional, Tuple

USAGE_URL = "https://api.spyfu.com/apis/accounts_api/v2/usage/month/{month}"
GROUPS = ("domain", "competitors", "ppc", "seo", "keywords", "overlap", "history")


def check_spyfu(api_id: str, secret_key: str) -> Tuple[bool, str]:
    """Try the credentials on SpyFu's usage endpoint. Never prints them."""
    token = base64.b64encode(f"{api_id}:{secret_key}".encode()).decode()
    request = urllib.request.Request(  # noqa: S310 (fixed https host)
        USAGE_URL.format(month=time.strftime("%Y-%m", time.gmtime())),
        headers={"Authorization": f"Basic {token}", "Accept": "application/json",
                 "User-Agent": "spyfu-mcp (setup)"},
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310
            response.read()
            return True, "SpyFu accepted the credentials."
    except urllib.error.HTTPError as error:
        if error.code == 401:
            return False, (
                "SpyFu refused them (401). Check that you copied the API ID and the Secret "
                "Key from https://www.spyfu.com/account/api, and that your plan includes "
                "API access (Pro + AI or Team/Agency)."
            )
        return False, f"SpyFu answered with status {error.code}."
    except Exception as error:  # noqa: BLE001
        return False, f"Could not reach SpyFu ({type(error).__name__})."


def fernet_key() -> str:
    return base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()


# Sent to Railway on standard input, so they never appear in a command line.
SECRET_NAMES = (
    "SPYFU_SECRET_KEY",
    "SPYFU_MCP_URL_SECRET",
    "GOOGLE_OAUTH_CLIENT_SECRET",
    "SPYFU_MCP_JWT_SIGNING_KEY",
    "SPYFU_MCP_STORAGE_KEY",
    "SPYFU_ALERT_WEBHOOK_URL",
)


def railway(*args: str, capture: bool = False, stdin: Optional[str] = None):
    exe = shutil.which("railway")
    if not exe:
        sys.exit("The Railway CLI is not installed. See https://docs.railway.com/guides/cli")
    return subprocess.run(  # noqa: S603
        [exe, *args], check=False, text=True, capture_output=capture, input=stdin
    )


def save_to_railway(service: str, values: Dict[str, str]) -> None:
    """Secrets one at a time on standard input, then the rest in one call.

    Only the last call may start a deploy, so a change means one redeploy.
    """
    for name in SECRET_NAMES:
        if name not in values:
            continue
        result = railway(
            "variable", "set", name, "--stdin", "--skip-deploys", "--service", service,
            capture=True, stdin=values[name],
        )
        if result.returncode != 0:
            sys.exit(f"Railway refused {name}:\n" + (result.stderr or "")[:300])
    plain = [f"{name}={value}" for name, value in values.items() if name not in SECRET_NAMES]
    result = railway("variable", "set", *plain, "--service", service, capture=True)
    if result.returncode != 0:
        sys.exit("Railway refused the settings:\n" + (result.stderr or "")[:300])


def railway_variables(service: str) -> Dict[str, str]:
    result = railway("variable", "list", "--service", service, "--json", capture=True)
    if result.returncode != 0:
        sys.exit(
            f"Could not read the '{service}' service on Railway. Run this from the project "
            "folder after `railway link`, and check `railway status`.\n" + (result.stderr or "")[:300]
        )
    try:
        return json.loads(result.stdout or "{}")
    except ValueError:
        return {}


def write_private(path: Path, values: Dict[str, str], header: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [f"# {header}", "# Keep this file private. It holds your SpyFu API key.", ""]
    lines += [f"{name}={value}" for name, value in values.items()]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass  # Windows: the file is already private to your user profile


def main() -> None:
    parser = argparse.ArgumentParser(prog="spyfu-mcp-setup", description=__doc__.split("\n")[0])
    parser.add_argument("--target", choices=("local", "railway", "env-file"))
    parser.add_argument("--auth", choices=("secret-url", "google"), default="secret-url")
    parser.add_argument("--budget", type=float)
    parser.add_argument("--row-limit", type=int)
    parser.add_argument("--max-rows", type=int)
    parser.add_argument("--country")
    parser.add_argument("--tools")
    parser.add_argument("--allowed-emails")
    parser.add_argument("--service", default="spyfu-mcp")
    parser.add_argument("--webhook", action="store_true")
    parser.add_argument("--check-only", action="store_true")
    args = parser.parse_args()
    if not args.check_only and not args.target:
        parser.error("choose --target local, railway or env-file (or use --check-only)")
    if args.tools:
        unknown = [t for t in args.tools.replace(",", " ").split() if t not in GROUPS]
        if unknown:
            parser.error(f"unknown tool group(s) {unknown}; choose from {', '.join(GROUPS)}")
    hosted = args.target in ("railway", "env-file")
    if hosted and args.auth == "google" and not args.allowed_emails:
        parser.error("--auth google needs --allowed-emails (the Google account(s) allowed in)")

    print("SpyFu API credentials, from https://www.spyfu.com/account/api\n")
    api_id = input("SpyFu API ID: ").strip()
    secret_key = getpass.getpass("Secret Key (hidden as you type or paste): ").strip()
    if not api_id or not secret_key:
        sys.exit("Both values are needed. Nothing was saved.")

    ok, why = check_spyfu(api_id, secret_key)
    print(f"\n{why}")
    if not ok:
        sys.exit("Nothing was saved.")
    if args.check_only:
        return

    values: Dict[str, str] = {"SPYFU_API_ID": api_id, "SPYFU_SECRET_KEY": secret_key}
    if args.budget is not None:
        values["SPYFU_MONTHLY_BUDGET_USD"] = f"{args.budget:g}"
    if args.row_limit is not None:
        values["SPYFU_MONTHLY_ROW_LIMIT"] = str(args.row_limit)
    if args.max_rows is not None:
        values["SPYFU_MAX_ROWS"] = str(args.max_rows)
    if args.country:
        values["SPYFU_COUNTRY"] = args.country.upper()
    if args.tools:
        values["SPYFU_TOOLS"] = " ".join(args.tools.replace(",", " ").split())
    if args.webhook:
        address = getpass.getpass("Alert webhook address (hidden): ").strip()
        if not address.startswith("https://"):
            sys.exit("A webhook address starts with https://. Nothing was saved.")
        values["SPYFU_ALERT_WEBHOOK_URL"] = address

    if args.target == "local":
        path = Path(os.getenv("SPYFU_MCP_DATA_DIR") or Path.home() / ".spyfu-mcp") / "settings.env"
        write_private(path, values, "Settings for the SpyFu MCP server on this computer.")
        print(f"\nSaved to {path}")
        print("Now add the server to your AI app (README, 'Option 1: on your computer').")
        print("Your key is read from that file, so it does not go in the app's settings.")
        return

    existing = railway_variables(args.service) if args.target == "railway" else {}
    values["SPYFU_MCP_AUTH"] = args.auth
    if args.auth == "secret-url":
        values["SPYFU_MCP_URL_SECRET"] = (
            existing.get("SPYFU_MCP_URL_SECRET") or secrets.token_urlsafe(32)
        )
    else:
        print("\nGoogle sign-in: from your OAuth client in the Google Cloud console.")
        values["GOOGLE_OAUTH_CLIENT_ID"] = input("Google OAuth client ID: ").strip()
        values["GOOGLE_OAUTH_CLIENT_SECRET"] = getpass.getpass("Google OAuth client secret (hidden): ").strip()
        if not values["GOOGLE_OAUTH_CLIENT_ID"] or not values["GOOGLE_OAUTH_CLIENT_SECRET"]:
            sys.exit("Both Google values are needed. Nothing was saved.")
        values["SPYFU_MCP_ALLOWED_EMAILS"] = " ".join(args.allowed_emails.replace(",", " ").split())
        values["SPYFU_MCP_JWT_SIGNING_KEY"] = (
            existing.get("SPYFU_MCP_JWT_SIGNING_KEY") or secrets.token_urlsafe(48)
        )
        values["SPYFU_MCP_STORAGE_KEY"] = existing.get("SPYFU_MCP_STORAGE_KEY") or fernet_key()

    if args.target == "railway":
        values["PORT"] = "8000"
        save_to_railway(args.service, values)
        print(f"\nSaved on the '{args.service}' Railway service: {', '.join(values)}.")
    else:
        path = Path.cwd() / ".env"
        write_private(path, values, "Settings for the SpyFu MCP server (Docker --env-file).")
        print(f"\nSaved to {path} (ignored by git). Pass it to Docker with --env-file .env")

    if args.auth == "secret-url":
        print(
            "\nYour connector address is your server's public address followed by:\n\n"
            f"    /{values['SPYFU_MCP_URL_SECRET']}/mcp\n\n"
            "Treat the whole address like a password: anyone who has it can spend your\n"
            "SpyFu budget. Do not paste it into a chat. To change it, delete the\n"
            "SPYFU_MCP_URL_SECRET variable and run this script again."
        )
    else:
        print(
            "\nIn the Google Cloud console, add this Authorized redirect URI to the OAuth\n"
            "client:  <your server's public address>/oauth2callback\n"
            "Your connector address is:  <your server's public address>/mcp"
        )


if __name__ == "__main__":
    main()
