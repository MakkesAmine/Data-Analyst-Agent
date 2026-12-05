"""Tests for the check of the numbers an explanation cites (no model, no database)."""

from decimal import Decimal

from agent_api.figures import (
    cited_numbers,
    figure_sources,
    unsupported_numbers,
    without_unsupported,
)

NBSP, NARROW_NBSP = " ", " "
STATES = [["SP", 41746], ["RJ", 12852], ["MG", 11635]]


def test_french_formats():
    text = f"96{NARROW_NBSP}478 commandes, soit 12,5{NBSP}% du total et 1,5 article chacune."
    assert cited_numbers(text, "fr") == [
        (f"96{NARROW_NBSP}478", Decimal("96478")),
        (f"12,5{NBSP}%", Decimal("12.5")),
        ("1,5", Decimal("1.5")),
    ]


def test_french_thousands_with_a_space_or_a_dot():
    values = [value for _, value in cited_numbers("1 234 567 clients et 96.478 avis", "fr")]
    assert values == [Decimal("1234567"), Decimal("96478")]


def test_french_text_with_a_decimal_point():
    # Models often copy a value from the rows as it is, with its decimal point.
    text = "Le premier arrive en tête avec 249640.7. Le second a 3.14 de moyenne."
    values = [value for _, value in cited_numbers(text, "fr")]
    assert values == [Decimal("249640.7"), Decimal("3.14")]
    assert unsupported_numbers(text, "fr", [["a", 249640.7], ["b", 3.14]], "") == []


def test_english_formats():
    assert cited_numbers("96,478 orders, 12.5% of them late.", "en") == [
        ("96,478", Decimal("96478")),
        ("12.5%", Decimal("12.5")),
    ]


def test_a_comma_after_a_number_is_punctuation():
    values = [value for _, value in cited_numbers("En 2017, 3 États dominent.", "fr")]
    assert values == [Decimal("2017"), Decimal("3")]


def test_digits_inside_words_are_not_numbers():
    assert cited_numbers("Le Q4 et le top10 restent stables.", "fr") == []


def test_rounding():
    rows = [["SP", 33.3333]]
    assert unsupported_numbers("La moyenne est de 33,3.", "fr", rows, "") == []
    assert unsupported_numbers("La moyenne est de 33.", "fr", rows, "") == []
    assert unsupported_numbers("La moyenne est de 33,4.", "fr", rows, "") == ["33,4"]


def test_a_percentage_can_be_a_proportion():
    rows = [[0.125]]
    assert unsupported_numbers("Soit 12,5 % des commandes.", "fr", rows, "") == []
    assert unsupported_numbers("Soit 12,5 commandes.", "fr", rows, "") == ["12,5"]


def test_an_invented_number_is_detected():
    text = "SP has 41,746 customers and RJ has 57 more than MG."
    assert unsupported_numbers(text, "en", STATES, "") == ["57"]


def test_year_from_a_date_cell():
    rows = [["2017-11-01", 7544]]
    text = "Le pic est en novembre 2017, avec 7 544 commandes."
    assert unsupported_numbers(text, "fr", rows, "") == []


def test_numbers_from_question_and_row_count_are_allowed():
    question = "Quels sont les 5 États avec le plus de clients ?"
    text = "Voici les 3 premiers des 5 États demandés."
    assert unsupported_numbers(text, "fr", STATES, question) == []
    text = "The query found 1,000 rows."
    assert unsupported_numbers(text, "en", STATES, "", row_count=1000) == []


def test_a_negative_value_matches_its_size():
    assert unsupported_numbers("Une baisse de 3,5 %.", "fr", [[-3.5]], "") == []


def test_without_unsupported():
    text = "SP has 41,746 customers. RJ has 57 more than MG! Most customers live in the south-east."
    assert without_unsupported(text, "en", STATES, "") == (
        "SP has 41,746 customers. Most customers live in the south-east."
    )
    assert without_unsupported("Il y a 57 clients.", "fr", STATES, "") == (
        "Les chiffres sont dans le tableau."
    )
    assert without_unsupported("There are 57.", "en", STATES, "") == "The figures are in the table."


def test_a_correct_text_is_unchanged():
    text = "SP a 41 746 clients.\nC'est le premier État."
    assert without_unsupported(text, "fr", STATES, "") == text


def test_each_figure_points_to_the_cell_it_comes_from():
    text = "SP compte 41 746 clients et RJ 12 852 ; ensemble, 3 États."
    found = figure_sources(text, "fr", STATES)
    assert [(item.text, item.row, item.column) for item in found] == [
        ("41 746", 0, 1),
        ("12 852", 1, 1),
        ("3", None, None),  # the number of rows, not a cell
    ]
    assert all(text[item.start : item.end] == item.text for item in found)


def test_a_rounded_figure_or_a_percentage_finds_its_cell():
    rows = [["credit_card", 163.3214], ["voucher", 0.125]]
    found = figure_sources("163.32 on average; 12.5% of payments.", "en", rows)
    assert [(item.text, item.row, item.column) for item in found] == [
        ("163.32", 0, 1),
        ("12.5%", 1, 1),
    ]
