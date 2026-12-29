# SpyFu MCP: an unofficial MCP server for the SpyFu API.
FROM python:3.13-slim

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends curl ca-certificates tzdata util-linux \
    && rm -rf /var/lib/apt/lists/*

# Every dependency at an exact, pinned version (see requirements.in).
COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY spyfu_mcp /app/spyfu_mcp
COPY docker/entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh \
    && useradd --create-home --shell /bin/bash app

# Non-secret defaults. Secrets are set as variables on the host, never here.
# Mount a volume at /data so the spend total (and Google sign-in) survive restarts.
ENV SPYFU_MCP_DATA_DIR=/data \
    PORT=8000 \
    PYTHONUNBUFFERED=1

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=10s --start-period=40s --retries=3 \
    CMD sh -c 'curl -fsS "http://localhost:${PORT:-8000}/health" || exit 1'

ENTRYPOINT ["/entrypoint.sh"]
