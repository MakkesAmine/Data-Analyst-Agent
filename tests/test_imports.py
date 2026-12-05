import importlib

import pytest


@pytest.mark.parametrize(
    "name",
    [
        "mcp_server",
        "agent_api",
        "evaluation",
        "loaders",
        "langgraph",
        "mcp",
        "sqlglot",
        "psycopg",
        "fastapi",
        "mlflow",
    ],
)
def test_package_imports(name):
    assert importlib.import_module(name) is not None
