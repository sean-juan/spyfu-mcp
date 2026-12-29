#!/bin/sh
# Starts as root only to make the data folder writable, then drops to the
# unprivileged "app" user before any server code runs.
set -e

DATA_ROOT="${SPYFU_MCP_DATA_DIR:-/data}"
mkdir -p "$DATA_ROOT/oauth"
chown -R app:app "$DATA_ROOT"
chmod 700 "$DATA_ROOT" "$DATA_ROOT/oauth"

cd /app
exec setpriv --reuid=app --regid=app --init-groups \
    env HOME=/home/app \
    python -m spyfu_mcp --http
