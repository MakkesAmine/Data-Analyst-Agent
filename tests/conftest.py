"""Shared fixtures."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import NamedTuple

import psycopg
import pytest
from psycopg import sql

from loaders import bird
from loaders.settings import admin_dsn, readonly_dsn

BIRD_TEST_DB = "bird_test"
DESCRIPTION_HEADER = [
    "original_column_name",
    "column_name",
    "column_description",
    "data_format",
    "value_description",
]


@pytest.fixture(scope="session")
def require_db():
    """Skip the test when the PostgreSQL container is not running."""
    try:
        with psycopg.connect(admin_dsn("postgres"), connect_timeout=3):
            pass
    except psycopg.OperationalError:
        pytest.skip("PostgreSQL is not reachable: start it with `docker compose up -d db`")


class BirdMetaDb(NamedTuple):
    dsn: str
    readonly_dsn: str
    extract_dir: Path
    report: bird.MetadataReport


def _drop_database(name: str, *, create: bool = False) -> None:
    with psycopg.connect(admin_dsn("postgres"), autocommit=True) as conn:
        drop = sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)")
        conn.execute(drop.format(sql.Identifier(name)))
        if create:
            conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))


def _write_description(path: Path, rows: list[list[str]], encoding: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding=encoding, newline="") as f:
        csv.writer(f, lineterminator="\n").writerows([DESCRIPTION_HEADER, *rows])


@pytest.fixture(scope="session")
def bird_meta_db(require_db, tmp_path_factory):
    """A throwaway bird_test database shaped like BIRD, with its descriptions applied.

    Tables, descriptions and dev_tables.json are invented for the tests: superhero and
    hero_power belong to the "superhero" scope, atom to "toxicology". One description file
    is written in cp1252, as 4 of the 75 real files are.
    """
    _drop_database(BIRD_TEST_DB, create=True)
    dsn = admin_dsn(BIRD_TEST_DB)
    with psycopg.connect(dsn) as conn:
        conn.execute(
            'CREATE TABLE superhero (id integer PRIMARY KEY, superhero_name text, "Full Name" text,'
            " height_cm integer);"
            " CREATE TABLE hero_power (hero_id integer REFERENCES superhero, power_id integer);"
            " CREATE TABLE atom (atom_id text PRIMARY KEY, element text);"
        )
        conn.execute(bird.GRANTS_SQL.read_text(encoding="utf-8"))

    extract_dir = tmp_path_factory.mktemp("bird_extracted")
    minidev = extract_dir / "MINIDEV"
    minidev.mkdir()
    (minidev / "dev_tables.json").write_text(
        json.dumps(
            [
                {"db_id": "superhero", "table_names_original": ["superhero", "hero_power"]},
                {"db_id": "toxicology", "table_names_original": ["atom"]},
            ]
        ),
        encoding="utf-8",
    )
    databases = minidev / "dev_databases"
    _write_description(
        databases / "superhero" / "database_description" / "superhero.csv",
        [
            ["id", "", "the unique identifier of the superhero", "integer", ""],
            ["superhero_name", "", "the name of the superhero", "text", "may be a nickname"],
            ["full name ", "", "the full name of the superhero", "text", ""],
            ["height_cm", "", "", "integer", ""],
            ["secret_identity", "", "not a column of the table", "text", ""],
        ],
        encoding="utf-8",
    )
    _write_description(
        databases / "toxicology" / "database_description" / "atom.csv",
        [
            ["atom_id", "", "the unique id of atoms", "text", ""],
            ["element", "", "the element of the atom", "text", "n: nitrogen (azote, élément 7)"],
        ],
        encoding="cp1252",
    )

    report = bird.apply_metadata(extract_dir, dsn)
    yield BirdMetaDb(dsn, readonly_dsn(BIRD_TEST_DB), extract_dir, report)
    _drop_database(BIRD_TEST_DB)


MCP_TEST_DB = "mcp_test"


@pytest.fixture(scope="session")
def mcp_db(require_db, tmp_path_factory):
    """A throwaway mcp_test database loaded with the synthetic mini Olist; returns its name."""
    from support.mini_olist import write_mini_olist

    from loaders import olist

    _drop_database(MCP_TEST_DB, create=True)
    olist.load_olist(write_mini_olist(tmp_path_factory.mktemp("olist")), admin_dsn(MCP_TEST_DB))
    yield MCP_TEST_DB
    _drop_database(MCP_TEST_DB)


@pytest.fixture(scope="session")
def ro_pool(mcp_db):
    """A pool of analyst_ro connections to mcp_test, built the way the MCP server builds it."""
    from mcp_server.config import ServerSettings
    from mcp_server.db import make_pool

    pool = make_pool(ServerSettings(mcp_database=mcp_db))
    yield pool
    pool.close()


@pytest.fixture(scope="session")
def bird_ro_pool(bird_meta_db):
    """A pool of analyst_ro connections to bird_test, which has scopes and mixed-case names."""
    from mcp_server.config import ServerSettings
    from mcp_server.db import make_pool

    pool = make_pool(ServerSettings(mcp_database=BIRD_TEST_DB))
    yield pool
    pool.close()
