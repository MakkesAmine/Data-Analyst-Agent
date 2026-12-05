"""The measures of each run, logged in MLflow, and the table of every run.

  uv run python -m evaluation.report

Every question of the run counts: an answer the agent gave up on, or a run that failed, scores
0 and stays in the denominator. MLflow keeps its runs in mlruns/ (not versioned).
"""

from __future__ import annotations

import os
import statistics
import sys
from collections import defaultdict
from collections.abc import Sequence
from pathlib import Path

from pydantic import BaseModel

from agent_api.prompts import PROMPT_VERSIONS
from evaluation import oneshot
from evaluation.run import RESULTS_DIR, AnswerLine, read_lines
from loaders.settings import PROJECT_ROOT

EXPERIMENT = "bird-minidev"
TRACKING_URI = (PROJECT_ROOT / "mlruns").as_uri()
RUN_ID_FILE = "mlflow_run_id.txt"


class Metrics(BaseModel):
    questions: int
    ex: float  # share of questions answered right, 0 to 1
    ex_by_difficulty: dict[str, float]
    median_seconds: float
    p95_seconds: float
    mean_llm_calls: float
    mean_input_tokens: float
    mean_output_tokens: float
    corrected: int  # questions whose first query failed
    correction_success: float  # among them, the share that ended with a query that ran
    format_retry_rate: float
    failed: int  # the agent gave up
    errors: int  # the run itself failed
    gold_errors: int


def _percentile(values: Sequence[float], share: float) -> float:
    ordered = sorted(values)
    if not ordered:
        return 0.0
    index = min(len(ordered) - 1, max(0, round(share * len(ordered) + 0.5) - 1))
    return ordered[index]


def _mean(values: Sequence[float]) -> float:
    return statistics.fmean(values) if values else 0.0


def summarize(lines: Sequence[AnswerLine]) -> Metrics:
    by_difficulty: dict[str, list[int]] = defaultdict(list)
    for line in lines:
        by_difficulty[line.difficulty].append(line.ex)
    corrected = [line for line in lines if line.stats.corrections > 0]
    seconds = [line.seconds for line in lines if line.status != "error"]
    return Metrics(
        questions=len(lines),
        ex=_mean([line.ex for line in lines]),
        ex_by_difficulty={key: _mean(values) for key, values in sorted(by_difficulty.items())},
        median_seconds=statistics.median(seconds) if seconds else 0.0,
        p95_seconds=_percentile(seconds, 0.95),
        mean_llm_calls=_mean([line.stats.llm_calls for line in lines]),
        mean_input_tokens=_mean([line.stats.input_tokens for line in lines]),
        mean_output_tokens=_mean([line.stats.output_tokens for line in lines]),
        corrected=len(corrected),
        correction_success=_mean([line.status == "answered" for line in corrected]),
        format_retry_rate=_mean([line.stats.format_retries > 0 for line in lines]),
        failed=sum(line.status == "failed" for line in lines),
        errors=sum(line.status == "error" for line in lines),
        gold_errors=sum(line.gold_error is not None for line in lines),
    )


def log_metrics(
    metrics: dict[str, float],
    params: dict[str, str],
    *,
    experiment: str = EXPERIMENT,
    tracking_uri: str = TRACKING_URI,
) -> str:
    """One MLflow run with the parameters and the measures; returns its id."""
    os.environ.setdefault("MLFLOW_ALLOW_FILE_STORE", "true")
    import mlflow

    mlflow.set_tracking_uri(tracking_uri)
    mlflow.set_experiment(experiment)
    name = f"{params['set']}/{params['config']}/{params['model']}"
    with mlflow.start_run(run_name=name) as run:
        mlflow.log_params(params)
        mlflow.log_metrics({key: float(value) for key, value in metrics.items()})
    return run.info.run_id


def log_run(metrics: Metrics, params: dict[str, str], *, tracking_uri: str = TRACKING_URI) -> str:
    flat = metrics.model_dump(exclude={"ex_by_difficulty"})
    flat |= {f"ex_{key}": value for key, value in metrics.ex_by_difficulty.items()}
    return log_metrics(flat, params, tracking_uri=tracking_uri)


def prompt_params(config: str) -> dict[str, str]:
    """The version of each prompt the configuration uses."""
    if config == "oneshot":
        return {f"prompt_{oneshot.PROMPT_NAME}": str(oneshot.PROMPT_VERSION)}
    return {f"prompt_{name}": str(version) for name, version in PROMPT_VERSIONS.items()}


def _params(lines: Sequence[AnswerLine], set_name: str) -> dict[str, str]:
    first = lines[0]
    return {"set": set_name, "config": first.config, "model": first.model} | prompt_params(
        first.config
    )


def log_results(path: Path, *, set_name: str, tracking_uri: str = TRACKING_URI) -> str:
    lines = read_lines(path)
    run_id = log_run(summarize(lines), _params(lines, set_name), tracking_uri=tracking_uri)
    (path.parent / RUN_ID_FILE).write_text(run_id + "\n", encoding="utf-8")
    return run_id


def table(results_dir: Path = RESULTS_DIR) -> str:
    """One row per run: set, configuration, model, questions, EX and the main costs."""
    rows = ["set | config | model | n | EX | median s | p95 s | calls | tokens in/out | MLflow"]
    for path in sorted(results_dir.glob("*/*/*/answers.jsonl")):
        lines = read_lines(path)
        if not lines:
            continue
        metrics = summarize(lines)
        id_file = path.parent / RUN_ID_FILE
        run_id = id_file.read_text(encoding="utf-8").strip()[:8] if id_file.exists() else "-"
        set_name, config = path.parts[-4], path.parts[-3]
        rows.append(
            f"{set_name} | {config} | {lines[0].model} | {metrics.questions}"
            f" | {metrics.ex:.1%} | {metrics.median_seconds:.1f} | {metrics.p95_seconds:.1f}"
            f" | {metrics.mean_llm_calls:.1f}"
            f" | {metrics.mean_input_tokens:.0f}/{metrics.mean_output_tokens:.0f} | {run_id}"
        )
    return "\n".join(rows)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    print(table())
