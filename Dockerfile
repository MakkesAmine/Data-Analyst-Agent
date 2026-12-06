# The Python side of the project: the MCP server and the API (one image, two commands).
FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.11.20 /uv /uvx /bin/

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/app/.venv \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH"
WORKDIR /app

# The libraries first: this layer is reused as long as only the code changes.
COPY pyproject.toml uv.lock ./
COPY agent_api/pyproject.toml agent_api/
COPY mcp_server/pyproject.toml mcp_server/
COPY evaluation/pyproject.toml evaluation/
COPY loaders/pyproject.toml loaders/
RUN uv sync --frozen --no-dev --package agent-api --no-install-workspace

COPY mcp_server mcp_server
COPY agent_api agent_api
COPY docker/start.sh start.sh
RUN uv sync --frozen --no-dev --package agent-api

RUN useradd --create-home agent
USER agent
EXPOSE 8000 8765
CMD ["uvicorn", "agent_api.api:make_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
