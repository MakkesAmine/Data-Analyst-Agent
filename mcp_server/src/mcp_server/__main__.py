"""Start the MCP server.

  uv run python -m mcp_server                     stdio, on the database set in .env (olist)
  uv run python -m mcp_server --database bird     stdio, on the BIRD database
  uv run python -m mcp_server --transport http    streamable HTTP on http://127.0.0.1:8765/mcp

With stdio, the client starts the server and talks to it on stdin and stdout: logs go to stderr.
MCP_LOG_LEVEL=WARNING keeps only the warnings (default INFO: one line per request).
"""

from __future__ import annotations

import argparse
from collections.abc import Sequence

from psycopg_pool import PoolTimeout

from mcp_server.config import ServerSettings
from mcp_server.db import make_pool
from mcp_server.server import build_server

STARTUP_TIMEOUT_S = 10


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m mcp_server", description="Read-only MCP server for PostgreSQL."
    )
    parser.add_argument("--transport", choices=("stdio", "http"), default="stdio")
    parser.add_argument(
        "--database",
        choices=("olist", "bird"),
        help="database to serve (default: MCP_DATABASE from .env, else olist)",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> None:
    args = parse_args(argv)
    settings = ServerSettings(**({"mcp_database": args.database} if args.database else {}))
    pool = make_pool(settings)
    try:
        try:
            pool.wait(timeout=STARTUP_TIMEOUT_S)
        except PoolTimeout:
            raise SystemExit(
                f"PostgreSQL is not reachable at {settings.pg_host}:{settings.pg_port}"
                f" (database {settings.mcp_database}): start it with `docker compose up -d db`"
            ) from None
        server = build_server(
            pool,
            host=settings.mcp_host,
            port=settings.mcp_port,
            log_level=settings.mcp_log_level,
        )
        server.run("streamable-http" if args.transport == "http" else "stdio")
    finally:
        pool.close()


if __name__ == "__main__":
    main()
