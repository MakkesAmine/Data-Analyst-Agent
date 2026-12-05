"""Tests for the Olist loader, on a tiny synthetic copy of the dataset.

The rows below are invented for the tests: they only mimic the shape of the Kaggle files.
They are written to a temporary folder, and loaded into a throwaway database (olist_test),
never into the real olist database.
"""

import csv
import zipfile

import psycopg
import pytest
from psycopg import sql

from loaders import olist
from loaders.settings import admin_dsn, readonly_dsn

TEST_DB = "olist_test"
MULTILINE_COMMENT = 'Chegou rápido!\nRecomendo, "ótimo" vendedor.\nObrigada, São Paulo.'

MINI_OLIST = {
    "customers": [
        [
            "customer_id",
            "customer_unique_id",
            "customer_zip_code_prefix",
            "customer_city",
            "customer_state",
        ],
        ["c1", "u1", "01037", "sao paulo", "SP"],
        ["c2", "u2", "22041", "rio de janeiro", "RJ"],
        ["c3", "u1", "01037", "sao paulo", "SP"],
    ],
    "geolocation": [
        [
            "geolocation_zip_code_prefix",
            "geolocation_lat",
            "geolocation_lng",
            "geolocation_city",
            "geolocation_state",
        ],
        ["01037", "-23.5", "-46.6", "são paulo", "SP"],
        ["01037", "-23.7", "-46.8", "sao paulo", "SP"],
        ["22041", "-22.9", "-43.2", "rio de janeiro", "RJ"],
    ],
    "sellers": [
        ["seller_id", "seller_zip_code_prefix", "seller_city", "seller_state"],
        ["s1", "13023", "campinas", "SP"],
        ["s2", "22041", "rio de janeiro", "RJ"],
    ],
    "product_category_name_translation": [
        ["product_category_name", "product_category_name_english"],
        ["beleza_saude", "health_beauty"],
        ["informatica_acessorios", "computers_accessories"],
    ],
    "products": [
        [
            "product_id",
            "product_category_name",
            "product_name_lenght",
            "product_description_lenght",
            "product_photos_qty",
            "product_weight_g",
            "product_length_cm",
            "product_height_cm",
            "product_width_cm",
        ],
        ["p1", "beleza_saude", "40", "287", "1", "225", "16", "10", "14"],
        ["p2", "informatica_acessorios", "52", "1100", "3", "700", "30", "8", "20"],
        ["p3", "", "", "", "", "300", "20", "5", "15"],
    ],
    "orders": [
        [
            "order_id",
            "customer_id",
            "order_status",
            "order_purchase_timestamp",
            "order_approved_at",
            "order_delivered_carrier_date",
            "order_delivered_customer_date",
            "order_estimated_delivery_date",
        ],
        [
            "o1",
            "c1",
            "delivered",
            "2017-10-02 10:56:33",
            "2017-10-02 11:07:15",
            "2017-10-04 19:55:00",
            "2017-10-10 21:25:13",
            "2017-10-18 00:00:00",
        ],
        [
            "o2",
            "c2",
            "delivered",
            "2018-01-10 09:00:00",
            "2018-01-10 09:30:00",
            "2018-01-12 15:00:00",
            "2018-01-20 18:00:00",
            "2018-01-25 00:00:00",
        ],
        ["o3", "c3", "canceled", "2018-03-01 12:00:00", "", "", "", "2018-03-20 00:00:00"],
    ],
    "order_items": [
        [
            "order_id",
            "order_item_id",
            "product_id",
            "seller_id",
            "shipping_limit_date",
            "price",
            "freight_value",
        ],
        ["o1", "1", "p1", "s1", "2017-10-06 11:07:15", "29.99", "8.72"],
        ["o2", "1", "p2", "s2", "2018-01-15 09:30:00", "120.00", "15.10"],
        ["o2", "2", "p3", "s2", "2018-01-15 09:30:00", "35.50", "15.10"],
    ],
    "order_payments": [
        ["order_id", "payment_sequential", "payment_type", "payment_installments", "payment_value"],
        ["o1", "1", "credit_card", "1", "38.71"],
        ["o2", "1", "boleto", "1", "100.00"],
        ["o2", "2", "voucher", "1", "85.80"],
    ],
    # r1 covers two orders, as a few reviews do in the real data.
    "order_reviews": [
        [
            "review_id",
            "order_id",
            "review_score",
            "review_comment_title",
            "review_comment_message",
            "review_creation_date",
            "review_answer_timestamp",
        ],
        ["r1", "o1", "5", "Ótimo", MULTILINE_COMMENT, "2017-10-11 00:00:00", "2017-10-12 10:00:00"],
        ["r1", "o2", "5", "", "", "2018-01-21 00:00:00", "2018-01-22 08:00:00"],
        ["r2", "o3", "1", "", "Pedido cancelado.", "2018-03-21 00:00:00", "2018-03-21 09:00:00"],
    ],
}


def write_mini_olist(folder):
    folder.mkdir(parents=True, exist_ok=True)
    for table, rows in MINI_OLIST.items():
        # One file starts with a byte-order mark, as some Kaggle exports do.
        encoding = "utf-8-sig" if table == "product_category_name_translation" else "utf-8"
        path = folder / olist.CSV_FILES[table]
        with path.open("w", encoding=encoding, newline="") as f:
            csv.writer(f, lineterminator="\n").writerows(rows)
    return folder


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
