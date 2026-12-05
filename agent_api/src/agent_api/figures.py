"""Check the numbers an explanation cites: each one must come from the result.

A number is accepted when a permitted value, rounded to as many decimals as the number is
written with, equals it. The permitted values are the cells of the rows the model saw, the
numbers inside text cells (the year of a date), the numbers of the question and the number
of rows. A percentage may also be a proportion (12,5 % for 0.125). Signs are ignored: a
model writes "a drop of 3.5%" for -3.5.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterator, Sequence
from decimal import ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal, InvalidOperation, localcontext
from typing import Literal, NamedTuple

Language = Literal["fr", "en"]

FIXED_SENTENCE: dict[Language, str] = {
    "fr": "Les chiffres sont dans le tableau.",
    "en": "The figures are in the table.",
}

_SPACES = "   "  # space, no-break space, narrow no-break space
_PERCENT = rf"(?P<percent>[{_SPACES}]?%)?"
# Not inside a word or another number ("Q4", "top10"); a comma or dot followed by a space is
# punctuation. French: decimal comma, thousands separated by a space or a dot; without
# thousands, a dot is also a decimal mark, since models copy values from the rows as they are.
# English: decimal point, thousands separated by a comma.
_NUMBER: dict[Language, re.Pattern[str]] = {
    "fr": re.compile(
        rf"(?<![\w.,])(?P<number>(?P<grouped>\d{{1,3}}(?:[{_SPACES}.]\d{{3}})+(?:,\d+)?)"
        rf"|\d+(?:[,.]\d+)?)(?!\w){_PERCENT}"
    ),
    "en": re.compile(
        rf"(?<![\w.,])(?P<number>\d{{1,3}}(?:,\d{{3}})+(?:\.\d+)?|\d+(?:\.\d+)?)(?!\w){_PERCENT}"
    ),
}
_DECIMAL_MARK: dict[Language, str] = {"fr": ",", "en": "."}
_IN_TEXT = re.compile(r"\d+(?:\.\d+)?")
_SENTENCE_END = re.compile(r"(?<=[.!?…])\s+")


class _Cited(NamedTuple):
    text: str
    value: Decimal
    decimals: int
    percent: bool
    start: int
    end: int


class FigureSource(NamedTuple):
    """A figure of the text, and the cell it comes from (None when it is not a cell)."""

    start: int
    end: int
    text: str
    row: int | None
    column: int | None


def _cited(text: str, language: Language) -> Iterator[_Cited]:
    mark = _DECIMAL_MARK[language]
    for match in _NUMBER[language].finditer(text):
        number = match["number"]
        if language == "fr" and match["grouped"] is None:
            number = number.replace(".", mark)
        whole, _, fraction = number.partition(mark)
        digits = re.sub(r"\D", "", whole)
        value = Decimal(f"{digits}.{fraction}" if fraction else digits)
        percent = match["percent"] is not None
        yield _Cited(match[0], value, len(fraction), percent, match.start(), match.end())


def cited_numbers(text: str, language: Language) -> list[tuple[str, Decimal]]:
    """Each number of the text, as written (with its '%' if any) and as a value."""
    return [(found.text, found.value) for found in _cited(text, language)]


def _cell_values(cell: object) -> Iterator[Decimal]:
    if isinstance(cell, bool) or cell is None:
        return
    if isinstance(cell, int):
        yield Decimal(cell)
    elif isinstance(cell, float):
        if math.isfinite(cell):
            yield Decimal(repr(cell))
    elif isinstance(cell, str):
        yield from (Decimal(number) for number in _IN_TEXT.findall(cell))
    elif isinstance(cell, list):
        for item in cell:
            yield from _cell_values(item)


def _permitted(
    rows: Sequence[Sequence[object]], question: str, language: Language, row_count: int | None
) -> set[Decimal]:
    values = {value for row in rows for cell in row for value in _cell_values(cell)}
    values.update(found.value for found in _cited(question, language))
    values.add(Decimal(len(rows)))
    if row_count is not None:
        values.add(Decimal(row_count))
    return {abs(value) for value in values}


def _rounds_to(value: Decimal, decimals: int, target: Decimal) -> bool:
    unit = Decimal(1).scaleb(-decimals)
    with localcontext() as context:
        context.prec = 60
        try:
            return any(
                value.quantize(unit, rounding=rounding) == target
                for rounding in (ROUND_HALF_UP, ROUND_HALF_EVEN)
            )
        except InvalidOperation:
            return False


def _is_supported(found: _Cited, permitted: set[Decimal]) -> bool:
    candidates = permitted | {value * 100 for value in permitted} if found.percent else permitted
    return any(_rounds_to(value, found.decimals, found.value) for value in candidates)


def _from_cell(found: _Cited, cell: object) -> bool:
    return _is_supported(found, {abs(value) for value in _cell_values(cell)})


def figure_sources(
    text: str, language: Language, rows: Sequence[Sequence[object]]
) -> list[FigureSource]:
    """Where each figure of the text comes from: the first cell that gives it, rounded as it
    is written. A figure from the question or the number of rows has no cell."""
    sources = []
    for found in _cited(text, language):
        cells = (
            (row, column)
            for row, values in enumerate(rows)
            for column, cell in enumerate(values)
            if _from_cell(found, cell)
        )
        sources.append(FigureSource(found.start, found.end, found.text, *next(cells, (None, None))))
    return sources


def _unsupported(text: str, language: Language, permitted: set[Decimal]) -> list[str]:
    return [found.text for found in _cited(text, language) if not _is_supported(found, permitted)]


def unsupported_numbers(
    text: str,
    language: Language,
    rows: Sequence[Sequence[object]],
    question: str,
    *,
    row_count: int | None = None,
) -> list[str]:
    """The numbers of the text that do not come from the result, as written.

    rows are the rows the model saw; row_count is the size of the whole result, when the
    model was told it.
    """
    return _unsupported(text, language, _permitted(rows, question, language, row_count))


def without_unsupported(
    text: str,
    language: Language,
    rows: Sequence[Sequence[object]],
    question: str,
    *,
    row_count: int | None = None,
) -> str:
    """The text without its sentences that cite an unsupported number.

    A correct text comes back unchanged; when no sentence is left, a fixed sentence says
    that the figures are in the table.
    """
    permitted = _permitted(rows, question, language, row_count)
    if not _unsupported(text, language, permitted):
        return text
    sentences = _SENTENCE_END.split(text.strip())
    kept = [sentence for sentence in sentences if not _unsupported(sentence, language, permitted)]
    return " ".join(kept) if kept else FIXED_SENTENCE[language]
