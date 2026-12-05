"""Tests for the Olist loader, on a tiny synthetic copy of the dataset.

The rows (tests/support/mini_olist.py) are invented: they only mimic the shape of the Kaggle
files. They are written to a temporary folder, and loaded into a throwaway database (olist_test),
never into the real olist database.
"""

import csv
import zipfile

import psycopg
import pytest
from psycopg import sql
from support.mini_olist import MULTILINE_COMMENT, write_mini_olist

from loaders import olist
from loaders.settings import admin_dsn, readonly_dsn

TEST_DB = "olist_test"


def csv_record_count(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        return sum(1 for _ in csv.reader(f)) - 1


@pytest.fixture
def mini_folder(tmp_path):
    return write_mini_olist(tmp_path / "olist")


@pytest.fixture(scope="module")
def test_dsn(require_db):
    with psycopg.connect(admin_dsn("postgres"), autocommit=True) as conn:
        conn.execute(
            sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(TEST_DB))
        )
        conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(TEST_DB)))
    yield admin_dsn(TEST_DB)
    with psycopg.connect(admin_dsn("postgres"), autocommit=True) as conn:
        conn.execute(
            sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(TEST_DB))
        )


def query(dsn, statement, params=()):
    with psycopg.connect(dsn) as conn:
        return conn.execute(statement, params).fetchall()


@pytest.mark.db
def test_load_counts_match_csv_records(mini_folder, test_dsn):
    counts = olist.load_olist(mini_folder, test_dsn)
    assert list(counts) == list(olist.OLIST_TABLES)
    for table, filename in olist.CSV_FILES.items():
        if table != "geolocation":
            assert counts[table] == csv_record_count(mini_folder / filename), table


@pytest.mark.db
def test_geolocation_one_row_per_prefix(mini_folder, test_dsn):
    counts = olist.load_olist(mini_folder, test_dsn)
    assert counts["geolocation"] == 2
    lat, lng, city = query(
        test_dsn,
        "SELECT geolocation_lat, geolocation_lng, geolocation_city FROM geolocation"
        " WHERE geolocation_zip_code_prefix = '01037'",
    )[0]
    assert (lat, lng) == pytest.approx((-23.6, -46.7))
    assert city == "sao paulo"  # alphabetical order puts "sao" before "são"


@pytest.mark.db
def test_multiline_accented_comment_survives(mini_folder, test_dsn):
    olist.load_olist(mini_folder, test_dsn)
    rows = query(
        test_dsn,
        "SELECT review_comment_title, review_comment_message FROM order_reviews"
        " WHERE review_id = 'r1' AND order_id = 'o1'",
    )
    assert rows == [("Ótimo", MULTILINE_COMMENT)]


@pytest.mark.db
def test_text_and_empty_fields_are_kept_as_written(mini_folder, test_dsn):
    olist.load_olist(mini_folder, test_dsn)
    assert query(
        test_dsn, "SELECT customer_zip_code_prefix FROM customers WHERE customer_id = 'c1'"
    ) == [("01037",)]
    assert query(
        test_dsn,
        "SELECT product_category_name, product_name_lenght FROM products WHERE product_id = 'p3'",
    ) == [(None, None)]


@pytest.mark.db
def test_reload_is_idempotent(mini_folder, test_dsn):
    first = olist.load_olist(mini_folder, test_dsn)
    second = olist.load_olist(mini_folder, test_dsn)
    assert first == second


@pytest.mark.db
def test_zip_source_gives_same_counts(mini_folder, tmp_path, test_dsn):
    archive = tmp_path / "brazilian-ecommerce.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        for path in mini_folder.iterdir():
            zf.write(path, path.name)
    assert olist.load_olist(archive, test_dsn) == olist.load_olist(mini_folder, test_dsn)


@pytest.mark.db
def test_readonly_role_can_read_loaded_tables(mini_folder, test_dsn):
    olist.load_olist(mini_folder, test_dsn)
    assert query(readonly_dsn(TEST_DB), "SELECT count(*) FROM orders") == [(3,)]


@pytest.mark.db
def test_every_olist_column_has_a_comment(mini_folder, test_dsn):
    olist.load_olist(mini_folder, test_dsn)
    tables = list(olist.OLIST_TABLES)
    tables_without = query(
        test_dsn,
        "SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace"
        " WHERE n.nspname = 'public' AND c.relname = ANY(%s)"
        " AND obj_description(c.oid, 'pg_class') IS NULL",
        (tables,),
    )
    columns = query(
        test_dsn,
        "SELECT c.relname, a.attname, col_description(c.oid, a.attnum)"
        " FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace"
        " JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped"
        " WHERE n.nspname = 'public' AND c.relname = ANY(%s)",
        (tables,),
    )
    assert tables_without == []
    assert len(columns) == 52
    assert [(t, c) for t, c, comment in columns if not comment] == []


@pytest.mark.db
def test_unexpected_header_gives_clear_error(mini_folder, test_dsn):
    path = mini_folder / olist.CSV_FILES["sellers"]
    path.write_text("seller_id,zip,city,state\ns1,13023,campinas,SP\n", encoding="utf-8")
    with pytest.raises(SystemExit, match="unexpected columns"):
        olist.load_olist(mini_folder, test_dsn)


def test_missing_source_gives_clear_error(tmp_path):
    missing = tmp_path / "nowhere"
    with pytest.raises(SystemExit) as excinfo:
        olist.load_olist(missing, "dbname=unused")
    message = str(excinfo.value)
    assert str(missing) in message
    assert olist.KAGGLE_URL in message


def test_missing_csv_is_named(mini_folder):
    (mini_folder / olist.CSV_FILES["sellers"]).unlink()
    with pytest.raises(SystemExit, match="olist_sellers_dataset.csv"):
        olist.load_olist(mini_folder, "dbname=unused")
