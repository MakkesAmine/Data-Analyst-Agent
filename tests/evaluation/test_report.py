"""Tests for the measures of a run and their MLflow record (no model, no database)."""

import pytest

from agent_api.structured import RunStats
from evaluation.report import log_results, log_run, summarize, table
from evaluation.run import AnswerLine


def line(question_id, ex, *, status="answered", difficulty="challenging", seconds=1.0, **stats):
    return AnswerLine(
        question_id=question_id,
        db_id="superhero",
        difficulty=difficulty,
        config="agent",
        model="ollama:m",
        status=status,
        ex=ex,
        seconds=seconds,
        stats=RunStats(**stats),
    )


LINES = [
    line(1, 1, seconds=2.0, llm_calls=3, input_tokens=100, output_tokens=10),
    line(2, 0, status="failed", seconds=4.0, llm_calls=5, corrections=2, format_retries=1),
    line(3, 1, difficulty="simple", seconds=1.0, llm_calls=4, corrections=1),
    line(4, 0, status="error"),
]


def test_summarize():
    metrics = summarize(LINES)
    assert metrics.questions == 4
    assert metrics.ex == 0.5  # the failed answer and the failed run stay in the denominator
    assert metrics.ex_by_difficulty == {"challenging": 1 / 3, "simple": 1.0}
    assert metrics.median_seconds == 2.0  # the failed run has no duration
    assert metrics.p95_seconds == 4.0
    assert metrics.mean_llm_calls == 3.0
    assert (metrics.corrected, metrics.correction_success) == (2, 0.5)
    assert metrics.format_retry_rate == 0.25
    assert (metrics.failed, metrics.errors, metrics.gold_errors) == (1, 1, 0)


def test_summarize_nothing():
    metrics = summarize([])
    assert (metrics.questions, metrics.ex, metrics.p95_seconds) == (0, 0.0, 0.0)


def test_log_run_writes_an_mlflow_run(tmp_path):
    mlflow = pytest.importorskip("mlflow")
    uri = (tmp_path / "mlruns").as_uri()
    params = {"set": "quick30", "config": "agent", "model": "ollama:m"}
    run_id = log_run(summarize(LINES), params, tracking_uri=uri)
    mlflow.set_tracking_uri(uri)
    run = mlflow.get_run(run_id)
    assert run.info.run_name == "quick30/agent/ollama:m"
    assert run.data.params["config"] == "agent"
    assert run.data.metrics["ex"] == 0.5
    assert run.data.metrics["ex_simple"] == 1.0


def test_log_results_keeps_the_run_id_and_the_table_shows_it(tmp_path):
    folder = tmp_path / "results" / "quick30" / "agent" / "ollama_m"
    folder.mkdir(parents=True)
    path = folder / "answers.jsonl"
    path.write_text("".join(item.model_dump_json() + "\n" for item in LINES), encoding="utf-8")
    run_id = log_results(path, set_name="quick30", tracking_uri=(tmp_path / "mlruns").as_uri())
    assert (folder / "mlflow_run_id.txt").read_text(encoding="utf-8").strip() == run_id
    rows = table(tmp_path / "results").splitlines()
    assert rows[1].startswith("quick30 | agent | ollama:m | 4 | 50.0%")
    assert rows[1].endswith(run_id[:8])
