"""Tests for the execution accuracy (EX), on the synthetic mini Olist (mcp_test).

The queries run with the read-only role, as in a real evaluation.
"""

import psycopg
import pytest

from evaluation.scoring import Execution, execute, same_result, score
from loaders.settings import readonly_dsn

pytestmark = pytest.mark.db

GOLD = "SELECT customer_state, count(*) FROM customers GROUP BY 1"


@pytest.fixture
def conn(mcp_db):
    with psycopg.connect(readonly_dsn(mcp_db), autocommit=True) as connection:
        yield connection


def test_same_rows_in_another_order_or_repeated(conn):
    reordered = "SELECT customer_state, count(*) FROM customers GROUP BY 1 ORDER BY 2 ASC"
    assert score(conn, reordered, GOLD).ex == 1
    repeated = f"{GOLD} UNION ALL {GOLD}"
    assert score(conn, repeated, GOLD).ex == 1


def test_a_different_value_scores_0(conn):
    wrong = "SELECT customer_state, count(*) + 1 FROM customers GROUP BY 1"
    result = score(conn, wrong, GOLD)
    assert (result.ex, result.error) == (0, None)


def test_equal_values_of_other_types_match(conn):
    as_numeric = "SELECT customer_state, sum(1)::numeric FROM customers GROUP BY 1"
    assert score(conn, as_numeric, GOLD).ex == 1


def test_a_write_is_refused_before_it_runs(conn):
    result = score(conn, "DELETE FROM customers", GOLD)
    assert result.ex == 0
    assert result.error.startswith("refused:")
    assert conn.execute("SELECT count(*) FROM customers").fetchone() == (3,)


def test_an_sql_error_scores_0(conn):
    result = score(conn, "SELECT nope FROM customers", GOLD)
    assert result.ex == 0
    assert "UndefinedColumn" in result.error


def test_no_sql_scores_0(conn):
    assert score(conn, None, GOLD) == score(conn, "  ", GOLD)
    assert score(conn, None, GOLD).error == "no SQL"


def test_a_failing_gold_query_is_reported(conn):
    result = score(conn, GOLD, "SELECT nope")
    assert result.ex == 0
    assert result.gold_error is not None


def test_unhashable_values_are_compared(conn):
    arrays = "SELECT ARRAY[1, 2] AS a, '{\"k\": 1}'::jsonb AS j"
    first = execute(conn, arrays)
    assert first.ok
    assert same_result(first, execute(conn, arrays))


def test_two_failures_are_not_the_same_result():
    failed = Execution(ok=False, rows=[], error="x")
    assert not same_result(failed, failed)


def test_the_reference_query_skips_the_guard(conn):
    # pg_sleep is refused in a predicted query, but a reference query is trusted as it is.
    gold = "SELECT count(*) FROM orders WHERE pg_sleep(0) IS NOT NULL"
    result = score(conn, "SELECT count(*) FROM orders", gold)
    assert (result.ex, result.gold_error) == (1, None)


def test_a_failed_prediction_never_matches_an_empty_result(conn):
    result = score(conn, "SELECT nope FROM orders", "SELECT 1 WHERE false")
    assert result.ex == 0
