"""Tests for the full graph (understanding, clarification, chart, explanation) and the demo.

Same setup as test_graph_bench.py: a ScriptedModel with answers written in advance, and the
real MCP server connected in memory to the synthetic mini Olist (mcp_test).
"""

import json

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from support.fake_model import ScriptedModel
from support.mcp_memory import in_memory_database

from agent_api import nodes
from agent_api.graph import AgentContext, answer_clarification, ask, build_graph
from agent_api.nodes import guess_language
from agent_api.state import AgentAnswer, Clarification

STATES_SQL = (
    "SELECT customer_state, count(*) AS customers FROM customers GROUP BY 1 ORDER BY 2 DESC"
)
TABLES = '{"tables": ["customers"]}'
BAR = '{"kind": "bar", "x": "customer_state", "y": "customers"}'


def understood(kind="clear", language="fr", restated="Combien de clients par État ?", **extra):
    return json.dumps(
        {
            "kind": kind,
            "language": language,
            "restated": restated,
            "clarification": extra.get("clarification"),
            "choices": extra.get("choices", []),
            **({"tables": extra["tables"]} if "tables" in extra else {}),
        },
        ensure_ascii=False,
    )


async def run(
    pool,
    answers,
    question="Combien de clients par État ?",
    *,
    mode="full",
    explore=False,
    checkpointer=None,
):
    model = ScriptedModel(answers=answers)
    async with in_memory_database(pool) as db:
        context = AgentContext(models=[model], db=db, mode=mode, explore=explore)
        graph = build_graph(checkpointer=checkpointer)
        answer = await ask(graph, question, context=context, thread_id="t")
    return answer, model


def prompt(model, number):
    """The last message the model received in its call number `number` (from 1)."""
    return model.calls[number - 1][-1].content


@pytest.mark.db
async def test_full_happy_path(ro_pool):
    explanation = "SP compte 2 clients, et RJ en compte 1."
    answers = [understood(), TABLES, "done", STATES_SQL, BAR, explanation]
    answer, model = await run(ro_pool, answers, explore=True)
    assert isinstance(answer, AgentAnswer)
    assert answer.status == "answered"
    assert answer.language == "fr"
    assert answer.rows == [["SP", 2], ["RJ", 1]]
    assert answer.chart.kind == "bar"
    assert answer.chart.spec["mark"] == "bar"
    assert answer.explanation == explanation
    assert answer.stats.llm_calls == 6
    assert "- customers: " in prompt(model, 1)  # the tables, to judge if it is off topic
    assert "customer_state: nominal" in prompt(model, 5)
    assert "<rows>\ncustomer_state | customers\nSP | 2\nRJ | 1\n</rows>" in prompt(model, 6)
    assert "in French" in prompt(model, 6)


@pytest.mark.db
async def test_ambiguous_question_pauses_then_resumes(ro_pool):
    ambiguous = understood(
        "ambiguous",
        restated="Quels sont les meilleurs États ?",
        clarification="Les meilleurs selon quoi ?",
        choices=["par nombre de clients", "par nombre de commandes"],
    )
    model = ScriptedModel(answers=[ambiguous, TABLES, STATES_SQL, BAR, "SP compte 2 clients."])
    async with in_memory_database(ro_pool) as db:
        context = AgentContext(models=[model], db=db, explore=False)
        graph = build_graph(checkpointer=InMemorySaver())
        question = "Quels sont les meilleurs États ?"
        paused = await ask(graph, question, context=context, thread_id="a")
        assert paused == Clarification(
            question="Les meilleurs selon quoi ?",
            choices=["par nombre de clients", "par nombre de commandes"],
        )
        assert len(model.calls) == 1
        answer = await answer_clarification(
            graph, "par nombre de clients", context=context, thread_id="a"
        )
    assert answer.status == "answered"
    assert "Quels sont les meilleurs États ? (par nombre de clients)" in prompt(model, 2)
    assert answer.stats.llm_calls == 5


@pytest.mark.db
async def test_clarification_keeps_three_choices(ro_pool):
    four = understood(
        "ambiguous", clarification="Lesquels ?", choices=["un", "deux", "trois", "quatre"]
    )
    paused, _ = await run(ro_pool, [four], checkpointer=InMemorySaver())
    assert paused.choices == ["un", "deux", "trois"]


@pytest.mark.db
async def test_demo_clarification_goes_to_the_query(ro_pool):
    ambiguous = understood(
        "ambiguous",
        clarification="Les meilleurs selon quoi ?",
        choices=["par nombre de clients", "par nombre de commandes"],
        tables=["customers"],
    )
    model = ScriptedModel(answers=[ambiguous, STATES_SQL, "SP compte 2 clients."])
    async with in_memory_database(ro_pool) as db:
        context = AgentContext(models=[model], db=db, mode="demo")
        graph = build_graph(checkpointer=InMemorySaver())
        await ask(graph, "Quels sont les meilleurs États ?", context=context, thread_id="d")
        answer = await answer_clarification(
            graph, "par nombre de clients", context=context, thread_id="d"
        )
    assert answer.status == "answered"
    assert answer.stats.llm_calls == 3


@pytest.mark.db
async def test_ambiguous_without_two_choices_is_clear(ro_pool):
    vague = understood("ambiguous", clarification="Lesquels ?", choices=["un seul choix"])
    answer, _ = await run(ro_pool, [vague, TABLES, STATES_SQL, BAR, "SP compte 2 clients."])
    assert answer.status == "answered"


@pytest.mark.db
async def test_off_topic(ro_pool):
    off = understood("off_topic", language="en", restated="What is the weather in Paris?")
    answer, model = await run(ro_pool, [off], "What is the weather in Paris?")
    assert answer.status == "off_topic"
    assert answer.explanation == "I can't answer this question with these data."
    assert answer.sql is None
    assert len(model.calls) == 1


@pytest.mark.db
async def test_understanding_falls_back_to_a_clear_question(ro_pool):
    answers = ["not json", "still not json", TABLES, STATES_SQL, BAR, "SP compte 2 clients."]
    answer, model = await run(ro_pool, answers)
    assert answer.status == "answered"
    assert answer.language == "fr"
    assert "<question>\nCombien de clients par État ?\n</question>" in prompt(model, 3)


@pytest.mark.db
async def test_wrong_figure_is_regenerated(ro_pool):
    good = "SP compte 2 clients."
    answers = [understood(), TABLES, STATES_SQL, BAR, "SP compte 57 clients.", good]
    answer, model = await run(ro_pool, answers)
    assert answer.explanation == good
    assert "<rejected>\n57\n</rejected>" in prompt(model, 6)
    assert answer.stats.llm_calls == 6


@pytest.mark.db
async def test_wrong_figure_twice_is_removed(ro_pool):
    second = "SP arrive en tête. RJ compte 99 clients."
    answers = [understood(), TABLES, STATES_SQL, BAR, "SP compte 57 clients.", second]
    answer, _ = await run(ro_pool, answers)
    assert answer.explanation == "SP arrive en tête."


@pytest.mark.db
async def test_numbers_of_the_original_question_are_allowed(ro_pool):
    restated = understood(restated="Quels sont les premiers États par nombre de clients ?")
    text = "Voici les 3 premiers États : SP compte 2 clients."
    answers = [restated, TABLES, STATES_SQL, BAR, text]
    answer, _ = await run(ro_pool, answers, "Quels sont les 3 premiers États ?")
    assert answer.explanation == text


@pytest.mark.db
async def test_an_empty_explanation_becomes_the_fixed_sentence(ro_pool):
    """gpt-oss-20b sometimes gives its reasoning only: the text left is empty."""
    answers = [understood(), TABLES, STATES_SQL, BAR, "   "]
    answer, _ = await run(ro_pool, answers)
    assert answer.status == "answered"
    assert answer.explanation == "Les chiffres sont dans le tableau."


@pytest.mark.db
async def test_explanation_of_a_truncated_result(ro_pool, monkeypatch):
    monkeypatch.setattr(nodes, "QUERY_MAX_ROWS", 1)
    answers = [understood(), TABLES, STATES_SQL, BAR, "SP arrive en tête."]
    answer, model = await run(ro_pool, answers)
    assert answer.truncated
    assert "The result has more than 1 rows." in prompt(model, 5)


@pytest.mark.db
async def test_explanation_sees_the_first_rows_only(ro_pool, monkeypatch):
    monkeypatch.setattr(nodes, "MODEL_ROWS", 1)
    answers = [understood(), TABLES, STATES_SQL, BAR, "SP arrive en tête."]
    _, model = await run(ro_pool, answers)
    assert "<rows>\ncustomer_state | customers\nSP | 2\n</rows>" in prompt(model, 5)


@pytest.mark.db
async def test_model_chart_choice_is_used(ro_pool):
    answers = [understood(), TABLES, STATES_SQL, '{"kind": "table"}', "SP compte 2 clients."]
    answer, _ = await run(ro_pool, answers)
    assert answer.chart.kind == "table"


@pytest.mark.db
async def test_invalid_chart_choice_uses_rules(ro_pool):
    wrong = '{"kind": "line", "x": "nope", "y": "customers"}'
    answers = [understood(), TABLES, STATES_SQL, wrong, "SP compte 2 clients."]
    answer, _ = await run(ro_pool, answers)
    chart = answer.chart
    assert (chart.kind, chart.x, chart.y) == ("bar", "customer_state", "customers")


@pytest.mark.db
async def test_failed_answer_has_a_fixed_message(ro_pool):
    answers = [understood(), TABLES, "DELETE FROM customers", "SELECT nope", "SELECT nope"]
    answer, model = await run(ro_pool, answers)
    assert answer.status == "failed"
    assert answer.chart is None
    assert answer.explanation.startswith("Je n'ai pas réussi")
    assert len(model.calls) == 5


@pytest.mark.db
async def test_follow_up_question(ro_pool):
    count = "SELECT count(*) AS n FROM orders"
    delivered = "SELECT count(*) AS n FROM orders WHERE order_status = 'delivered'"
    number = '{"kind": "number", "y": "n"}'
    first_answers = [
        understood(language="en", restated="How many orders are there?"),
        '{"tables": ["orders"]}',
        "DELETE FROM orders",
        count,
        number,
        "There are 3 orders.",
    ]
    second_answers = [
        understood(language="en", restated="How many orders were delivered?"),
        '{"tables": ["orders"]}',
        delivered,
        number,
        "2 orders were delivered.",
    ]
    model = ScriptedModel(answers=first_answers + second_answers)
    async with in_memory_database(ro_pool) as db:
        context = AgentContext(models=[model], db=db, explore=False)
        graph = build_graph(checkpointer=InMemorySaver())
        first = await ask(graph, "How many orders?", context=context, thread_id="f")
        second = await ask(graph, "And how many were delivered?", context=context, thread_id="f")
    assert first.stats.corrections == 1
    understand_prompt = prompt(model, 7)  # the history keeps the restated question
    assert f"Question: How many orders are there?\nSQL: {count}" in understand_prompt
    assert second.status == "answered"
    assert second.rows == [[2]]
    assert (second.stats.corrections, second.stats.llm_calls) == (0, 5)
    assert "<attempt>\nnone\n</attempt>" in prompt(model, 9)
    assert second.chart.kind == "number"


@pytest.mark.db
async def test_demo_mode_uses_three_calls(ro_pool):
    answers = [understood(tables=["customers"]), STATES_SQL, "SP compte 2 clients."]
    answer, _ = await run(ro_pool, answers, mode="demo", explore=True)
    assert answer.status == "answered"
    assert answer.tables == ["customers"]
    assert answer.stats.llm_calls == 3
    assert answer.chart.kind == "bar"
    assert answer.explanation == "SP compte 2 clients."


@pytest.mark.db
async def test_bench_mode_has_no_chart_or_explanation(ro_pool):
    answers = [TABLES, STATES_SQL]
    answer, _ = await run(ro_pool, answers, "How many customers per state?", mode="bench")
    assert answer.status == "answered"
    assert (answer.chart, answer.explanation, answer.language) == (None, None, None)
    assert answer.stats.llm_calls == 2


@pytest.mark.parametrize(
    ("text", "language"),
    [
        ("Combien de commandes en 2017 ?", "fr"),
        ("Quel est le panier moyen par mode de paiement ?", "fr"),
        ("Région SP ?", "fr"),  # the accent alone decides
        ("What are the 5 states with the most customers?", "en"),
        ("SP?", "en"),
    ],
)
def test_guess_language(text, language):
    assert guess_language(text) == language
