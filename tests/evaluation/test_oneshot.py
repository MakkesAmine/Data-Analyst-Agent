"""Tests for approach A, one query from one prompt (BIRD Mini-Dev's own baseline prompt)."""

import psycopg
import pytest
from support.fake_model import ScriptedModel

from evaluation.oneshot import answer_oneshot, bird_schema, oneshot_prompt
from loaders.settings import readonly_dsn


@pytest.mark.db
def test_schema_has_the_bird_format(mcp_db):
    with psycopg.connect(readonly_dsn(mcp_db), autocommit=True) as conn:
        schema = bird_schema(conn, scope=None)
    tables = schema.split("\n\n")
    assert tables[0].startswith("CREATE TABLE customers\n(\n `customer_id` TEXT NOT NULL,\n")
    assert all(table.endswith(");") for table in tables)
    assert {table.splitlines()[0] for table in tables} >= {
        "CREATE TABLE customers",
        "CREATE TABLE orders",
    }
    # The last column of a table has no comma.
    assert not tables[0].splitlines()[-2].endswith(",")


def test_prompt_with_external_knowledge():
    prompt = oneshot_prompt("CREATE TABLE t\n(\n `a` TEXT NULL\n);", "How many?", "a is x")
    assert prompt.startswith("CREATE TABLE t\n")
    assert (
        "-- Using valid PostgreSQL and understanding External Knowledge, answer the following"
        " questions for the tables provided above.\n-- How many?\n-- External Knowledge: a is x"
    ) in prompt
    assert "Generate the PostgreSQL for the above question after thinking step by step:" in prompt
    assert prompt.rstrip().endswith(
        "You only need to return the result PostgreSQL SQL code\nstart from SELECT"
    )


def test_prompt_without_external_knowledge():
    prompt = oneshot_prompt("CREATE TABLE t\n(\n `a` TEXT NULL\n);", "How many?", "")
    assert "External Knowledge" not in prompt
    assert "-- Using valid PostgreSQL, answer the following questions" in prompt


@pytest.mark.parametrize(
    "reply",
    [
        "SELECT count(*) FROM t",
        "```sql\nSELECT count(*) FROM t;\n```",
        "Here is the query:\nSELECT count(*) FROM t;",
    ],
)
async def test_answer_extracts_the_sql(reply):
    model = ScriptedModel(answers=[reply])
    sql, stats = await answer_oneshot(model, "prompt")
    assert sql == "SELECT count(*) FROM t"
    assert stats.llm_calls == 1
    assert model.calls[0][-1].content == "prompt"


@pytest.mark.db
def test_schema_of_a_scope(bird_meta_db):
    with psycopg.connect(bird_meta_db.readonly_dsn, autocommit=True) as conn:
        scoped = bird_schema(conn, scope="superhero")
        everything = bird_schema(conn, scope=None)
    names = {table.splitlines()[0] for table in scoped.split("\n\n")}
    assert names == {"CREATE TABLE hero_power", "CREATE TABLE superhero"}
    assert "CREATE TABLE atom" in everything
