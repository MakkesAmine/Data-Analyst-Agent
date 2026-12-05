"""Tests for the chart choice and the Vega-Lite specs (no model, no database)."""

from agent_api.charts import (
    BAR_MAX_ROWS,
    ChartChoice,
    build_chart,
    column_kinds,
    rule_choice,
    validate_choice,
)

MONTHS = (["month", "orders"], [["2017-01", 800], ["2017-02", 1780], ["2017-03", 2682]])
STATES = (
    ["customer_state", "customers"],
    [["SP", 41746], ["RJ", 12852], ["MG", 11635], ["RS", 5466], ["PR", 5045]],
)


def test_column_kinds():
    columns = ["month", "orders", "state", "flag", "day", "empty"]
    rows = [
        ["2017-01", 800, "SP", True, "2017-11-24T10:00:00", None],
        ["2017-02", 1.5, "RJ", False, "2017-11-25", None],
        [None, None, None, None, "2017-11-26T10:00:00.5+00:00", None],
    ]
    assert column_kinds(columns, rows) == {
        "month": "temporal",
        "orders": "quantitative",
        "state": "nominal",
        "flag": "nominal",
        "day": "temporal",
        "empty": "nominal",
    }


def test_rule_choice():
    assert rule_choice(*MONTHS) == ChartChoice(kind="line", x="month", y="orders")
    assert rule_choice(["total"], [[96478]]) == ChartChoice(kind="number", y="total")
    assert rule_choice(*STATES) == ChartChoice(kind="bar", x="customer_state", y="customers")
    assert rule_choice(["name"], [["a"], ["b"]]) == ChartChoice(kind="table")


def test_rule_choice_with_many_categories_is_a_table():
    rows = [[f"seller {number}", number] for number in range(31)]
    assert rule_choice(["seller", "sales"], rows) == ChartChoice(kind="table")


def test_empty_result_is_a_table():
    assert rule_choice(["month", "orders"], []) == ChartChoice(kind="table")


def test_validate_choice_accepts_good_choices():
    bar = ChartChoice(kind="bar", x="customer_state", y="customers")
    assert validate_choice(bar, *STATES) == bar
    line = ChartChoice(kind="line", x="month", y="orders")
    assert validate_choice(line, *MONTHS) == line
    assert validate_choice(ChartChoice(kind="table", x="month"), *MONTHS) == ChartChoice(
        kind="table"
    )
    number = ChartChoice(kind="number", y="total")
    assert validate_choice(number, ["total"], [[96478]]) == number
    assert validate_choice(ChartChoice(kind="number"), ["total"], [[5]]) == number


def test_validate_choice_rejects_bad_choices():
    assert validate_choice(ChartChoice(kind="bar", x="state", y="customers"), *STATES) is None
    swapped = ChartChoice(kind="bar", x="customers", y="customer_state")
    assert validate_choice(swapped, *STATES) is None
    scatter = ChartChoice(kind="scatter", x="customer_state", y="customers")
    assert validate_choice(scatter, *STATES) is None
    assert validate_choice(ChartChoice(kind="number", y="customers"), *STATES) is None
    assert validate_choice(ChartChoice(kind="line", x="month"), *MONTHS) is None
    same = ChartChoice(kind="scatter", x="orders", y="orders")
    assert validate_choice(same, *MONTHS) is None


def test_bar_spec():
    columns, rows = STATES[0], STATES[1][:3]
    chart = build_chart(ChartChoice(kind="bar", x="customer_state", y="customers"), columns, rows)
    spec = chart.spec
    assert spec["$schema"] == "https://vega.github.io/schema/vega-lite/v5.json"
    assert spec["mark"] == "bar"
    x, y = spec["encoding"]["x"], spec["encoding"]["y"]
    assert (x["field"], x["type"], x["sort"]) == ("customer_state", "nominal", "-y")
    assert (y["field"], y["type"]) == ("customers", "quantitative")
    assert spec["data"]["values"] == [
        {"customer_state": "SP", "customers": 41746},
        {"customer_state": "RJ", "customers": 12852},
        {"customer_state": "MG", "customers": 11635},
    ]


def test_line_spec_has_a_time_axis():
    spec = build_chart(ChartChoice(kind="line", x="month", y="orders"), *MONTHS).spec
    assert spec["mark"] == "line"
    assert spec["encoding"]["x"]["type"] == "temporal"


def test_bars_over_time_stay_in_time_order():
    x = build_chart(ChartChoice(kind="bar", x="month", y="orders"), *MONTHS).spec["encoding"]["x"]
    assert x["type"] == "ordinal"
    assert "sort" not in x


def test_field_names_are_escaped():
    choice = ChartChoice(kind="scatter", x="a.b", y="c[0]")
    chart = build_chart(choice, ["a.b", "c[0]"], [[1, 2], [3, 4]])
    x, y = chart.spec["encoding"]["x"], chart.spec["encoding"]["y"]
    assert (x["field"], x["title"]) == ("a\\.b", "a.b")
    assert y["field"] == "c\\[0\\]"
    assert chart.spec["data"]["values"][0] == {"a.b": 1, "c[0]": 2}


def test_number_and_table_have_no_spec():
    number = build_chart(ChartChoice(kind="number", y="total"), ["total"], [[5]])
    assert (number.kind, number.y, number.spec) == ("number", "total", None)
    assert build_chart(ChartChoice(kind="table"), *STATES).spec is None


def test_validate_choice_refuses_more_bars_than_the_rules_allow():
    """The rules draw bars up to BAR_MAX_ROWS; the model's choice gets the same limit."""
    columns = ["seller_id", "revenue"]
    many = [[f"s{i}", 1000 - i] for i in range(BAR_MAX_ROWS + 1)]
    bar = ChartChoice(kind="bar", x="seller_id", y="revenue")
    assert validate_choice(bar, columns, many[:BAR_MAX_ROWS]) == bar
    assert validate_choice(bar, columns, many) is None
    assert rule_choice(columns, many) == ChartChoice(kind="table")


def test_a_scatter_plot_uses_the_vega_lite_point_mark():
    """Vega-Lite has no "scatter" mark: the spec would not draw."""
    columns, rows = ["price", "freight"], [[10.5, 2.0], [99.9, 15.3]]
    spec = build_chart(ChartChoice(kind="scatter", x="price", y="freight"), columns, rows).spec
    assert spec["mark"] == "point"
    assert spec["encoding"]["x"]["type"] == "quantitative"
