"""Tests for the catalog tools.

They run on the synthetic mini Olist (mcp_test) and on the fake BIRD database (bird_test), which
has scopes and mixed-case names. Both databases are throwaway copies built by the fixtures.
"""

import pytest
from support.mini_olist import LONG_COMMENT

from loaders import olist
from mcp_server.catalog import (
    UnknownObjectError,
    describe_table,
    list_tables,
    match_name,
    sample_values,
)
from mcp_server.db import run_readonly


@pytest.mark.db
def test_list_tables_olist(ro_pool):
    tables = list_tables(ro_pool)
    assert sorted(t.name for t in tables) == sorted(olist.OLIST_TABLES)
    assert all(t.description for t in tables)
    assert all(t.scope is None for t in tables)
    assert all(t.row_estimate >= 0 for t in tables)


@pytest.mark.db
def test_scope_filter_is_ignored_without_scopes(ro_pool):
    """Olist has no meta.table_scope table: there is nothing to filter on."""
    assert len(list_tables(ro_pool, "superhero")) == len(olist.OLIST_TABLES)


@pytest.mark.db
def test_describe_orders(ro_pool):
    orders = describe_table(ro_pool, "orders")
    assert orders.name == "orders"
    assert orders.description
    columns = {column.name: column for column in orders.columns}
    assert list(columns)[:3] == ["order_id", "customer_id", "order_status"]
    assert columns["order_id"].primary_key is True
    assert columns["order_id"].nullable is False
    assert columns["customer_id"].primary_key is False
    assert columns["customer_id"].references == "customers.customer_id"
    assert columns["order_status"].references is None
    assert columns["order_approved_at"].nullable is True
    assert columns["order_purchase_timestamp"].type == "timestamp without time zone"
    assert all(column.description for column in orders.columns)


@pytest.mark.db
def test_describe_composite_key(ro_pool):
    columns = {column.name: column for column in describe_table(ro_pool, "order_items").columns}
    assert columns["order_id"].primary_key is True
    assert columns["order_item_id"].primary_key is True
    assert columns["product_id"].primary_key is False
    assert columns["order_id"].references == "orders.order_id"
    assert columns["seller_id"].references == "sellers.seller_id"


@pytest.mark.db
def test_describe_is_case_insensitive(ro_pool):
    assert describe_table(ro_pool, "ORDERS").name == "orders"


@pytest.mark.db
def test_unknown_table_suggests_names(ro_pool):
    with pytest.raises(UnknownObjectError, match="unknown table 'order'") as excinfo:
        describe_table(ro_pool, "order")
    assert "orders" in str(excinfo.value)


@pytest.mark.db
def test_unknown_column_suggests_names(ro_pool):
    with pytest.raises(UnknownObjectError, match="unknown column 'status'") as excinfo:
        sample_values(ro_pool, "orders", "status")
    assert "order_status" in str(excinfo.value)


@pytest.mark.db
def test_sample_values_most_frequent_first(ro_pool):
    values = sample_values(ro_pool, "order_items", "seller_id")
    assert [(v.value, v.count) for v in values] == [("s2", 2), ("s1", 1)]
    top = sample_values(ro_pool, "order_items", "seller_id", limit=1)
    assert [(v.value, v.count) for v in top] == [("s2", 2)]


@pytest.mark.db
def test_sample_values_skips_nulls(ro_pool):
    values = sample_values(ro_pool, "products", "product_category_name")
    assert sorted(v.value for v in values) == ["beleza_saude", "informatica_acessorios"]


@pytest.mark.db
def test_sample_values_rejects_injection(ro_pool):
    with pytest.raises(UnknownObjectError, match="unknown column"):
        sample_values(ro_pool, "orders", "order_status; DROP TABLE orders")
    with pytest.raises(UnknownObjectError, match="unknown table"):
        sample_values(ro_pool, 'orders" WHERE 1=1; --', "order_id")
    assert run_readonly(ro_pool, "SELECT count(*) FROM orders").rows == [[3]]


@pytest.mark.db
def test_sample_values_truncates_long_text(ro_pool):
    assert len(LONG_COMMENT) > 100
    values = sample_values(ro_pool, "order_reviews", "review_comment_message")
    cut = [v.value for v in values if v.value.startswith(LONG_COMMENT[:30])]
    assert cut == [LONG_COMMENT[:99] + "…"]
    assert len(cut[0]) == 100


@pytest.mark.db
def test_scope_filter(bird_ro_pool):
    tables = list_tables(bird_ro_pool, "superhero")
    assert sorted(t.name for t in tables) == ["hero_power", "superhero"]
    assert {t.scope for t in tables} == {"superhero"}


@pytest.mark.db
def test_unknown_scope_lists_known_scopes(bird_ro_pool):
    with pytest.raises(UnknownObjectError, match="unknown scope 'heroes'") as excinfo:
        list_tables(bird_ro_pool, "heroes")
    assert "superhero, toxicology" in str(excinfo.value)


@pytest.mark.db
def test_mixed_case_names(bird_ro_pool):
    superhero = describe_table(bird_ro_pool, "SuperHero")
    full_name = next(column for column in superhero.columns if column.name == "Full Name")
    assert full_name.description == "the full name of the superhero"
    hero_power = {
        column.name: column for column in describe_table(bird_ro_pool, "hero_power").columns
    }
    assert hero_power["hero_id"].references == "superhero.id"
    assert sample_values(bird_ro_pool, "superhero", "full name") == []


def test_match_name_rules():
    known = ["Orders", "orders", "Customers"]
    assert match_name("orders", known, "table") == "orders"  # the exact name wins
    assert match_name("customers", known, "table") == "Customers"  # unique when case is ignored
    with pytest.raises(UnknownObjectError, match="'ORDERS'.*Orders, orders"):
        match_name("ORDERS", known, "table")  # two names differ only by case: ask for the exact one
    with pytest.raises(UnknownObjectError, match="call list_tables"):
        match_name("zzz", known, "table")
