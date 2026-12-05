"""The chart of a result: the model picks a kind and two columns, the code builds the chart.

The model never writes Vega-Lite. Its choice is checked against the columns of the result;
when it does not fit, simple rules choose instead.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Any, Literal

from pydantic import BaseModel

ChartKind = Literal["bar", "line", "scatter", "number", "table"]
ColumnKind = Literal["quantitative", "temporal", "nominal"]

VEGA_LITE_SCHEMA = "https://vega.github.io/schema/vega-lite/v5.json"
BAR_MAX_ROWS = 30

# "2017-11", "2017-11-24", "2017-11-24T10:00:00", with optional fractions and time zone.
_ISO_DATE = re.compile(
    r"^\d{4}-\d{2}(?:-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}(?::?\d{2})?)?)?)?$"
)
# The column kinds each chart accepts, for x and for y.
_ACCEPTS: dict[str, tuple[set[ColumnKind], set[ColumnKind]]] = {
    "bar": ({"nominal", "temporal"}, {"quantitative"}),
    "line": ({"temporal", "quantitative"}, {"quantitative"}),
    "scatter": ({"quantitative"}, {"quantitative"}),
}


class ChartChoice(BaseModel):
    kind: ChartKind
    x: str | None = None
    y: str | None = None


class Chart(ChartChoice):
    spec: dict[str, Any] | None = None  # Vega-Lite; None for "number" and "table"


def _kind_of(values: Sequence[object]) -> ColumnKind:
    present = [value for value in values if value is not None]
    if not present:
        return "nominal"
    if all(isinstance(value, int | float) and not isinstance(value, bool) for value in present):
        return "quantitative"
    if all(isinstance(value, str) and _ISO_DATE.match(value) for value in present):
        return "temporal"
    return "nominal"


def column_kinds(columns: Sequence[str], rows: Sequence[Sequence[object]]) -> dict[str, ColumnKind]:
    return {name: _kind_of([row[index] for row in rows]) for index, name in enumerate(columns)}


def _single_number(
    columns: Sequence[str], rows: Sequence[Sequence[object]], kinds: dict[str, ColumnKind]
) -> bool:
    return len(rows) == 1 and len(columns) == 1 and kinds[columns[0]] == "quantitative"


def validate_choice(
    choice: ChartChoice, columns: Sequence[str], rows: Sequence[Sequence[object]]
) -> ChartChoice | None:
    """The model's choice if it fits the result, else None. Unused columns are dropped."""
    kinds = column_kinds(columns, rows)
    if any(name is not None and name not in kinds for name in (choice.x, choice.y)):
        return None
    if choice.kind == "table":
        return ChartChoice(kind="table")
    if choice.kind == "number":
        if _single_number(columns, rows, kinds):
            return ChartChoice(kind="number", y=columns[0])
        return None
    if choice.x is None or choice.y is None or choice.x == choice.y:
        return None
    if choice.kind == "bar" and len(rows) > BAR_MAX_ROWS:
        return None  # unreadable: the rules fall back to the table, as they would themselves
    x_kinds, y_kinds = _ACCEPTS[choice.kind]
    if kinds[choice.x] in x_kinds and kinds[choice.y] in y_kinds:
        return ChartChoice(kind=choice.kind, x=choice.x, y=choice.y)
    return None


def rule_choice(columns: Sequence[str], rows: Sequence[Sequence[object]]) -> ChartChoice:
    """The fallback when the model's choice is missing or does not fit."""
    kinds = column_kinds(columns, rows)
    if _single_number(columns, rows, kinds):
        return ChartChoice(kind="number", y=columns[0])

    def first(kind: ColumnKind) -> str | None:
        return next((name for name in columns if kinds[name] == kind), None)

    temporal, quantitative, nominal = first("temporal"), first("quantitative"), first("nominal")
    if temporal is not None and quantitative is not None:
        return ChartChoice(kind="line", x=temporal, y=quantitative)
    if nominal is not None and quantitative is not None and len(rows) <= BAR_MAX_ROWS:
        return ChartChoice(kind="bar", x=nominal, y=quantitative)
    return ChartChoice(kind="table")


def _field(name: str) -> str:
    """Vega-Lite reads '.' and '[ ]' in a field name as a path: escape them."""
    return re.sub(r"([.\[\]])", r"\\\1", name)


def build_chart(
    choice: ChartChoice, columns: Sequence[str], rows: Sequence[Sequence[object]]
) -> Chart:
    """The chart of a valid choice (see validate_choice and rule_choice), data included."""
    if choice.kind in ("number", "table") or choice.x is None or choice.y is None:
        return Chart(**choice.model_dump())
    x_type = column_kinds(columns, rows)[choice.x]
    x: dict[str, Any] = {"field": _field(choice.x), "type": x_type, "title": choice.x}
    y: dict[str, Any] = {"field": _field(choice.y), "type": "quantitative", "title": choice.y}
    tooltip = [dict(x), dict(y)]
    if choice.kind == "bar":
        if x_type == "temporal":
            x["type"] = "ordinal"  # one bar per period, in time order
        else:
            x["sort"] = "-y"  # the largest bar first
    spec = {
        "$schema": VEGA_LITE_SCHEMA,
        "data": {"values": [dict(zip(columns, row, strict=True)) for row in rows]},
        "mark": "point" if choice.kind == "scatter" else choice.kind,  # Vega-Lite's name
        "encoding": {"x": x, "y": y, "tooltip": tooltip},
    }
    return Chart(**choice.model_dump(), spec=spec)
