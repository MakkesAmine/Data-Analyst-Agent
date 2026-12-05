"""Tests for the SQL guard: one read-only statement, nothing that writes, locks or escapes."""

import pytest

from loaders import bird
from mcp_server.sql_guard import UnsafeSQLError, check_sql

REFUSED = [
    ("SELECT 1; DROP TABLE orders", "one statement"),
    ("DELETE FROM orders", "write"),
    ("WITH d AS (DELETE FROM orders RETURNING *) SELECT * FROM d", "write"),
    ("UPDATE orders SET order_status = 'x'", "write"),
    ("SELECT * INTO t FROM orders", "INTO"),
    ("SELECT * FROM orders FOR UPDATE", "lock"),
    ("COPY orders TO STDOUT", "only SELECT"),
    ("SET statement_timeout = 0", "only SELECT"),
    ("CALL p()", "only SELECT"),
    ("DO $$ BEGIN END $$", "only SELECT"),
    ("SELECT pg_sleep(20)", "function"),
    ("SELECT pg_catalog.pg_sleep(20)", "function"),
    ("SELECT set_config('statement_timeout', '0', false)", "function"),
    ("SELECT lo_import('/etc/passwd')", "function"),
    ("SELECT query_to_xml('delete from orders', true, true, '')", "function"),
    ("SELECT * FROM pg_ls_dir('/')", "function"),
    ("SELECT pg_try_advisory_lock(1)", "function"),
    ('SELECT U&"pg\\005fsleep"(1)', "function"),  # PostgreSQL reads this name as pg_sleep
    ("", "empty"),
    ("  ;  ", "empty"),
]

ACCEPTED = [
    "select count(*) from orders;",
    "WITH t AS (SELECT 1 AS x) SELECT x FROM t",
    "SELECT 1 UNION SELECT 2",
    "SELECT 'DELETE FROM orders' AS label",
    "-- note\nSELECT 1",
    'SELECT "Free Meal Count (Ages 5-17)" FROM frpm',
    "SELECT DISTINCT ON (customer_state) customer_state, customer_city FROM customers"
    " ORDER BY customer_state, customer_city",
    "SELECT count(*) FILTER (WHERE price > 100)::float FROM order_items",
    "SELECT order_id, rank() OVER (PARTITION BY customer_id ORDER BY order_purchase_timestamp)"
    " FROM orders",
    "SELECT * FROM customers WHERE customer_city ILIKE 'são%'",
    "(SELECT 1)",
]


@pytest.mark.parametrize(("query", "reason"), REFUSED)
def test_refuses(query, reason):
    with pytest.raises(UnsafeSQLError, match=reason):
        check_sql(query)


@pytest.mark.parametrize("query", ACCEPTED)
def test_accepts(query):
    assert check_sql(query) == query.strip().rstrip(";")


def test_returns_the_original_text_without_trailing_semicolons_or_comments():
    assert check_sql("  SELECT  1 ;; -- done\n") == "SELECT  1"


@pytest.mark.bird
def test_guard_accepts_all_bird_gold_sql():
    path = bird.RAW_DIR / bird.QUESTIONS_FILE
    if not path.is_file():
        pytest.skip("BIRD questions not downloaded: uv run python -m loaders.bird questions")
    refused = {}
    for question in bird.read_questions(path):
        try:
            check_sql(question["SQL"])
        except UnsafeSQLError as error:
            refused[question["question_id"]] = str(error)
    assert refused == {}, f"{len(refused)} reference queries refused: {refused}"
