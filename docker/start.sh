#!/usr/bin/env bash
# The whole back end in one container, for a host that runs a single service (Render):
# the MCP server listens on 127.0.0.1:8765, the API listens on $PORT and reaches it over HTTP.
# docker compose does not use this script: it runs the two as separate services.
set -euo pipefail

python -m mcp_server --transport http &
mcp=$!

# The API connects to the MCP server as it starts, so wait until the server listens.
for _ in $(seq 1 60); do
  if python -c "import socket; socket.create_connection(('127.0.0.1', 8765), 1).close()" 2>/dev/null; then
    break
  fi
  if ! kill -0 "$mcp" 2>/dev/null; then
    echo "the MCP server stopped while starting" >&2
    exit 1
  fi
  sleep 0.5
done

# Behind the host's proxy a request can come from the proxy's address: these options let the API
# read the caller's address from X-Forwarded-For. The free questions are counted by the id the
# browser sends; the address only counts for a request that has none.
uvicorn agent_api.api:make_app --factory --host 0.0.0.0 --port "${PORT:-8000}" \
  --proxy-headers --forwarded-allow-ips '*' &
api=$!

# When one of the two stops, stop the other too and exit, so the host restarts the service.
trap 'kill "$mcp" "$api" 2>/dev/null || true' TERM INT
status=0
wait -n "$mcp" "$api" || status=$?
kill "$mcp" "$api" 2>/dev/null || true
exit "$status"
