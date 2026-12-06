"""Tests for the agent's access to the database, through the real MCP server.

Most tests connect the agent's client to the server in memory, on the synthetic mini Olist
(mcp_test) or on bird_test. The last one starts the real server command over stdio.
"""

import pytest
from support.mcp_memory import in_memory_database

from agent_api.database import (
    SERVER_ENV,
    Database,
    DatabaseError,
    http_connection,
    open_database,
    quote_name,
    schema_text,
    stdio_connection,
)


@pytest.mark.db
async def test_list_tables_through_mcp(ro_pool):
    async with in_memory_database(ro_pool) as db:
        tables = await db.list_tables()
    assert len(tables) == 9
    assert "orders" in {table["name"] for table in tables}


@pytest.mark.db
async def test_list_tables_of_a_scope(bird_ro_pool):
    async with in_memory_database(bird_ro_pool) as db:
        tables = await db.list_tables("superhero")
        assert {table["name"] for table in tables} == {"superhero", "hero_power"}
        with pytest.raises(DatabaseError, match="unknown scope 'nope'"):
            await db.list_tables("nope")


@pytest.mark.db
async def test_run_query_returns_data(ro_pool):
    async with in_memory_database(ro_pool) as db:
        result = await db.run_query("SELECT count(*) AS n FROM orders")
    assert result.ok is True
    assert result.data["columns"] == ["n"]
    assert result.data["rows"] == [[3]]


@pytest.mark.db
async def test_refusal_is_a_result_not_an_exception(ro_pool):
    async with in_memory_database(ro_pool) as db:
        result = await db.run_query("DELETE FROM orders")
        assert result.ok is False
        assert result.text.startswith("refused: write operations are not allowed")
        assert result.data is None
        count = await db.run_query("SELECT count(*) FROM orders")
    assert count.data["rows"] == [[3]]


@pytest.mark.db
async def test_sql_error_is_a_result(ro_pool):
    async with in_memory_database(ro_pool) as db:
        result = await db.run_query("SELECT nope FROM orders")
    assert result.ok is False
    assert result.text.startswith("query failed:")
    assert 'column "nope" does not exist' in result.text


@pytest.mark.db
async def test_describe_unknown_table_raises(ro_pool):
    async with in_memory_database(ro_pool) as db:
        with pytest.raises(DatabaseError, match="unknown table 'nope'"):
            await db.describe(["orders", "nope"])


@pytest.mark.db
async def test_explore_tools(ro_pool):
    async with in_memory_database(ro_pool) as db:
        assert [tool.name for tool in db.explore_tools] == ["describe_table", "sample_values"]


@pytest.mark.db
async def test_schema_text(ro_pool):
    async with in_memory_database(ro_pool) as db:
        text = schema_text(await db.describe(["orders"]))
    lines = text.splitlines()
    assert lines[0].startswith("Table orders: Orders placed on the Olist marketplace")
    assert "- order_id text, PK: Order identifier." in lines
    assert (
        "- customer_id text, → customers.customer_id:"
        " Key to customers.customer_id (one customer_id per order)."
    ) in lines
    assert any(line.startswith("- order_purchase_timestamp timestamp:") for line in lines)


@pytest.mark.db
async def test_schema_text_quotes_names(bird_ro_pool):
    async with in_memory_database(bird_ro_pool) as db:
        text = schema_text(await db.describe(["superhero", "hero_power"]))
    assert '- "Full Name" text: the full name of the superhero' in text
    assert "- hero_id integer, → superhero.id" in text
    assert "\n\nTable hero_power" in text


def test_quote_name():
    assert quote_name("customer_id") == "customer_id"
    assert quote_name("Full Name") == '"Full Name"'
    assert quote_name("County") == '"County"'
    assert quote_name("cross") == '"cross"'
    assert quote_name('say "hi"') == '"say ""hi"""'


def test_schema_text_cuts_long_descriptions():
    long = "First line.\n" + "x" * 400
    table = {
        "name": "t",
        "description": None,
        "columns": [
            {
                "name": "a",
                "type": "character varying(20)",
                "primary_key": False,
                "references": None,
                "description": long,
            },
        ],
    }
    lines = schema_text([table]).splitlines()
    assert lines[0] == "Table t"
    name_and_type, description = lines[1].split(": ", 1)
    assert name_and_type == "- a varchar(20)"
    assert description.startswith("First line. | xxx")
    assert len(description) == 300
    assert description.endswith("…")


def test_missing_tool_is_named():
    with pytest.raises(ValueError, match="run_readonly_query"):
        Database([])


@pytest.fixture
def no_server_settings(monkeypatch):
    """An environment without any of the settings the MCP server child process is given."""
    for name in SERVER_ENV:
        monkeypatch.delenv(name, raising=False)


def test_connections(no_server_settings):
    plain = stdio_connection()
    assert (plain["transport"], plain["args"]) == ("stdio", ["-m", "mcp_server"])
    assert "env" not in plain
    assert stdio_connection("bird")["env"] == {"MCP_DATABASE": "bird"}
    assert http_connection() == {"transport": "streamable_http", "url": "http://127.0.0.1:8765/mcp"}


def test_the_server_gets_its_settings_and_nothing_else(no_server_settings, monkeypatch):
    """A server started without a .env file (CI, a container) reads these from the environment;
    the admin password and the model keys stay out of the child process."""
    monkeypatch.setenv("PG_HOST", "db.example.com")
    monkeypatch.setenv("PG_PORT", "5432")
    monkeypatch.setenv("ANALYST_RO_PASSWORD", "pw-readonly")
    monkeypatch.setenv("PGSSLMODE", "require")
    monkeypatch.setenv("PG_ADMIN_PASSWORD", "pw-admin")
    monkeypatch.setenv("GROQ_API_KEY", "key-model")
    assert stdio_connection("bird")["env"] == {
        "PG_HOST": "db.example.com",
        "PG_PORT": "5432",
        "ANALYST_RO_PASSWORD": "pw-readonly",
        "PGSSLMODE": "require",
        "MCP_DATABASE": "bird",
    }


@pytest.mark.db
async def test_open_database_over_stdio(mcp_db):
    async with open_database(stdio_connection(mcp_db)) as db:
        assert len(await db.list_tables()) == 9
        result = await db.run_query("SELECT count(*) AS n FROM orders")
    assert result.data["rows"] == [[3]]
