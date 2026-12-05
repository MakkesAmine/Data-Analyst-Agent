"""Tests for read-only query execution, on the synthetic mini Olist (mcp_test database)."""

import math
import time
from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest
from psycopg.conninfo import make_conninfo

from mcp_server.config import ServerSettings
from mcp_server.db import QueryFailed, make_pool, run_readonly, to_jsonable


@pytest.mark.db
def test_returns_columns_and_rows(ro_pool):
    result = run_readonly(ro_pool, "SELECT order_id, order_status FROM orders ORDER BY order_id")
    assert result.columns == ["order_id", "order_status"]
    assert result.row_count == 3
    assert len(result.rows) == 3
    assert result.truncated is False
    assert result.elapsed_ms >= 0


@pytest.mark.db
def test_truncates_at_max_rows(ro_pool):
    result = run_readonly(ro_pool, "SELECT order_id FROM orders", max_rows=2)
    assert result.row_count == 2
    assert result.truncated is True


@pytest.mark.db
def test_max_rows_is_capped(ro_pool):
    result = run_readonly(ro_pool, "SELECT * FROM generate_series(1, 1500)", max_rows=5000)
    assert result.row_count == 1000
    assert result.truncated is True


@pytest.mark.db
def test_huge_result_is_not_loaded(ro_pool):
    started = time.perf_counter()
    result = run_readonly(ro_pool, "SELECT * FROM generate_series(1, 2000000)", max_rows=10)
    assert time.perf_counter() - started < 3
    assert result.rows == [[n] for n in range(1, 11)]


@pytest.mark.db
def test_database_refuses_writes_even_without_guard(ro_pool):
    """No guard here: PostgreSQL itself refuses.

    A write hidden in a function call gets past the cursor and is stopped by the READ ONLY
    transaction. INSERT and a data-modifying WITH are already refused by the cursor, which
    only accepts SELECT and VALUES.
    """
    with pytest.raises(QueryFailed, match="read-only") as excinfo:
        run_readonly(ro_pool, "SELECT lo_create(0)")
    assert excinfo.value.sqlstate == "25006"
    for statement in (
        "INSERT INTO sellers VALUES ('s9', '1', 'x', 'SP')",
        "WITH d AS (DELETE FROM sellers RETURNING 1) SELECT * FROM d",
    ):
        with pytest.raises(QueryFailed):
            run_readonly(ro_pool, statement)
    assert run_readonly(ro_pool, "SELECT count(*) FROM sellers").rows == [[2]]


class ReadWriteByDefault(ServerSettings):
    """Sessions that start read-write, as if the role's read-only default had been removed."""

    def conninfo(self) -> str:
        return make_conninfo(super().conninfo(), options="-c default_transaction_read_only=off")


@pytest.mark.db
def test_transaction_is_read_only_even_if_the_role_is_not(mcp_db):
    """The role is read-only by default (db/init/10_roles.sh): run_readonly does not rely on it."""
    pool = make_pool(ReadWriteByDefault(mcp_database=mcp_db), max_size=1)
    try:
        with pytest.raises(QueryFailed, match="read-only"):
            run_readonly(pool, "SELECT lo_create(0)")
    finally:
        pool.close()


@pytest.mark.db
def test_timeout_is_reported(ro_pool):
    with pytest.raises(QueryFailed, match="longer than 1 s") as excinfo:
        run_readonly(ro_pool, "SELECT pg_sleep(3)", timeout_s=1)
    assert excinfo.value.sqlstate == "57014"


@pytest.mark.db
def test_session_settings_do_not_leak(mcp_db):
    """One connection, reused: nothing a query leaves on the session reaches the next query.

    A session-level advisory lock survives the rollback; only the reset (DISCARD ALL) frees it.
    """
    pool = make_pool(ServerSettings(mcp_database=mcp_db), max_size=1)
    try:
        run_readonly(pool, "SELECT set_config('search_path', 'nowhere', false)")
        run_readonly(pool, "SELECT pg_advisory_lock(42)")
        search_path = run_readonly(pool, "SELECT current_setting('search_path')")
        assert search_path.rows == [['"$user", public']]
        held = run_readonly(
            pool,
            "SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND pid = pg_backend_pid()",
        )
        assert held.rows == [[0]]
    finally:
        pool.close()


@pytest.mark.db
def test_bound_parameters(ro_pool):
    query = "SELECT order_id FROM orders WHERE customer_id = %s"
    assert run_readonly(ro_pool, query, ("c2",)).rows == [["o2"]]


@pytest.mark.db
def test_percent_sign_without_parameters(ro_pool):
    """A query from the model has no parameters: its % (LIKE, modulo) must stay as written."""
    like = "SELECT count(*) FROM customers WHERE customer_city LIKE 'sao%'"
    assert run_readonly(ro_pool, like).rows == [[2]]
    assert run_readonly(ro_pool, "SELECT 10 % 3").rows == [[1]]


@pytest.mark.db
def test_query_error_is_reported(ro_pool):
    with pytest.raises(QueryFailed, match="no_such_table") as excinfo:
        run_readonly(ro_pool, "SELECT * FROM no_such_table")
    assert excinfo.value.sqlstate == "42P01"
    assert run_readonly(ro_pool, "SELECT 1").rows == [[1]]


def test_to_jsonable():
    assert to_jsonable(Decimal("12.50")) == 12.5
    assert to_jsonable(datetime(2017, 11, 24, 10, 30)) == "2017-11-24T10:30:00"
    assert to_jsonable(date(2017, 11, 24)) == "2017-11-24"
    assert to_jsonable(timedelta(minutes=2)) == 120.0
    assert to_jsonable(b"\x00\x01") == "<2 bytes>"
    assert to_jsonable([Decimal("1"), None]) == [1.0, None]
    assert to_jsonable(float("nan")) is None
    assert to_jsonable(float("inf")) is None
    assert to_jsonable(Decimal("NaN")) is None
    assert to_jsonable(None) is None
    assert to_jsonable(True) is True
    assert to_jsonable("são") == "são"
    assert not math.isnan(to_jsonable(1.5))
