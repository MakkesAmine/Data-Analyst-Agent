"""The analyst_ro role can read, and nothing else."""

import psycopg
import pytest

from loaders.settings import readonly_dsn

pytestmark = pytest.mark.db


@pytest.fixture
def ro_conn(require_db):
    with psycopg.connect(readonly_dsn("olist"), autocommit=True) as conn:
        yield conn


def test_readonly_role_cannot_create_table(ro_conn):
    with pytest.raises(psycopg.Error) as excinfo:
        ro_conn.execute("CREATE TABLE t (x int)")
    message = str(excinfo.value).lower()
    assert "read-only" in message or "permission denied" in message


def test_privileges_hold_when_read_only_mode_is_off(ro_conn):
    """A client can switch read-only mode off for its session; privileges must still refuse."""
    ro_conn.execute("SET default_transaction_read_only = off")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        ro_conn.execute("CREATE TABLE t (x int)")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        ro_conn.execute("CREATE TEMP TABLE t (x int)")


def test_readonly_role_cannot_connect_app(require_db):
    with pytest.raises(psycopg.OperationalError, match="permission denied"):
        psycopg.connect(readonly_dsn("app"), connect_timeout=5)


def test_readonly_role_session_defaults(ro_conn):
    assert ro_conn.execute("SHOW statement_timeout").fetchone()[0] == "15s"
    assert ro_conn.execute("SHOW default_transaction_read_only").fetchone()[0] == "on"
