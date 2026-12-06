"""Tests for the command line.

The first tests check the options without any server. The others ask a whole question: the
command starts the real MCP server over stdio on the synthetic mini Olist (mcp_test), and a
ScriptedModel gives answers written in advance. capfd also catches what the server writes.
"""

import json

import pytest
from support.fake_model import ScriptedModel

from agent_api import cli
from agent_api.cli import main, model_specs, parse_args
from agent_api.database import SERVER_ENV

STATES_SQL = (
    "SELECT customer_state, count(*) AS customers FROM customers GROUP BY 1 ORDER BY 2 DESC"
)
TABLES = '{"tables": ["customers"]}'
BAR = '{"kind": "bar", "x": "customer_state", "y": "customers"}'
STEPS = ("understand", "choose_tables", "write_sql", "verify", "execute", "choose_chart")


def understood(kind="clear", **extra):
    return json.dumps(
        {
            "kind": kind,
            "language": "fr",
            "restated": "Combien de clients par État ?",
            "clarification": extra.get("clarification"),
            "choices": extra.get("choices", []),
        },
        ensure_ascii=False,
    )


def test_cli_defaults():
    args = parse_args(["How many orders?"])
    assert (args.question, args.database, args.scope, args.evidence) == (
        "How many orders?",
        None,
        None,
        None,
    )
    assert (args.mode, args.explore, args.model) == ("full", True, None)


def test_cli_options():
    args = parse_args(
        ["q", "--database", "bird", "--scope", "superhero", "--evidence", "hint"]
        + ["--mode", "bench", "--no-explore", "--model", "ollama:qwen2.5-coder:7b"]
    )
    assert (args.database, args.scope, args.evidence) == ("bird", "superhero", "hint")
    assert (args.mode, args.explore, args.model) == ("bench", False, "ollama:qwen2.5-coder:7b")


def test_model_specs_use_the_fallbacks_except_in_bench():
    env = {"LLM_MODEL": "groq:first", "LLM_FALLBACKS": "groq:second, ollama:third:7b,"}
    assert model_specs("full", None, env) == ["groq:first", "groq:second", "ollama:third:7b"]
    assert model_specs("demo", "ollama:mine", env)[0] == "ollama:mine"
    assert model_specs("bench", None, env) == ["groq:first"]


def test_server_connection_is_quiet(monkeypatch):
    for name in SERVER_ENV:
        monkeypatch.delenv(name, raising=False)
    connection = cli.server_connection("bird")
    assert connection["env"] == {"MCP_DATABASE": "bird", "MCP_LOG_LEVEL": "WARNING"}
    assert cli.server_connection()["env"] == {"MCP_LOG_LEVEL": "WARNING"}


def test_model_specs_need_a_model():
    with pytest.raises(ValueError, match="LLM_MODEL"):
        model_specs("full", None, {"LLM_MODEL": " "})


@pytest.mark.db
def test_cli_end_to_end(mcp_db, capfd, monkeypatch):
    monkeypatch.setattr(cli, "SHOWN_ROWS", 1)
    model = ScriptedModel(answers=[understood(), TABLES, STATES_SQL, BAR, "SP compte 2 clients."])
    argv = ["Combien de clients par État ?", "--database", mcp_db, "--no-explore"]
    code = main(argv, models=[model])
    out, _ = capfd.readouterr()
    assert code == 0
    assert "status: answered" in out
    assert STATES_SQL in out
    assert "rows: 2 (first 1 shown)" in out
    assert "customer_state | customers\n  SP | 2\n" in out
    assert "RJ | 1" not in out
    assert "chart: bar" in out
    assert "SP compte 2 clients." in out
    assert "5 model calls" in out
    assert all(f"  {step} " in out for step in STEPS)  # each step is shown when it ends


@pytest.mark.db
def test_cli_reads_the_clarification(mcp_db, capfd, monkeypatch):
    monkeypatch.setattr("builtins.input", lambda prompt="": "2")
    ambiguous = understood(
        "ambiguous",
        clarification="Les meilleurs selon quoi ?",
        choices=["par nombre de clients", "par nombre de commandes"],
    )
    model = ScriptedModel(answers=[ambiguous, TABLES, STATES_SQL, BAR, "SP compte 2 clients."])
    code = main(
        ["Quels sont les meilleurs États ?", "--database", mcp_db, "--no-explore"], models=[model]
    )
    out, _ = capfd.readouterr()
    assert code == 0
    assert (
        "Les meilleurs selon quoi ?\n  1. par nombre de clients\n  2. par nombre de commandes"
        in out
    )
    assert "(par nombre de commandes)" in model.calls[1][-1].content


@pytest.mark.db
def test_cli_failed_question_exits_with_1(mcp_db, capfd):
    answers = [understood(), TABLES, "DELETE FROM customers", "SELECT nope", "SELECT nope"]
    code = main(
        ["Combien ?", "--database", mcp_db, "--no-explore"], models=[ScriptedModel(answers=answers)]
    )
    out, _ = capfd.readouterr()
    assert code == 1
    assert "status: failed" in out
    assert "error: " in out
    assert "SELECT nope" in out


@pytest.mark.db
def test_cli_reports_an_error_in_one_line(mcp_db, capfd):
    code = main(["Combien ?", "--database", mcp_db], models=[ScriptedModel(answers=[])])
    _, err = capfd.readouterr()
    assert code == 1
    assert "error: AssertionError: the scripted model has no answer for call 1" in err
    assert "Traceback" not in err


@pytest.mark.parametrize(
    ("typed", "choice"),
    [("1", "un"), (" 2 ", "deux"), ("par mois", "par mois"), ("4", "4")],
)
def test_pick_choice(typed, choice):
    assert cli.pick_choice(typed, ["un", "deux", "trois"]) == choice
