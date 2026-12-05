"""Run one configuration on a set of BIRD questions, and score each answer (EX).

  uv run python -m evaluation.run --config agent --model ollama:qwen2.5-coder:7b --set quick30
  uv run python -m evaluation.run --config oneshot --model groq:openai/gpt-oss-120b --set subset100

Configurations: "agent" (the graph in bench mode), "agent-noexplore" (the same without the
exploration step) and "oneshot" (approach A, one call with BIRD's own prompt). A score comes
from one model only: no fallback model is used here.

Each answer is written to evaluation/results/<set>/<config>/<model>/answers.jsonl as soon as it
is scored, and a question already written is not asked again: a stopped run resumes where it
stopped. A per-minute limit of the provider makes the runner wait and ask again; a daily limit
stops it cleanly, to resume the next day. When every question of the set has an answer, the
run is logged in MLflow.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
import time
from collections.abc import Awaitable, Callable, Sequence
from functools import partial
from pathlib import Path

import psycopg
from langchain_core.language_models import BaseChatModel
from pydantic import BaseModel, ValidationError

from agent_api.cli import server_connection
from agent_api.database import Database, open_database
from agent_api.graph import AgentContext, ask, build_graph
from agent_api.llm import build_models, rate_limit_error, rate_limit_kind, with_rotation
from agent_api.state import AgentAnswer
from agent_api.structured import RunStats
from evaluation.oneshot import answer_oneshot, bird_schema, oneshot_prompt
from evaluation.questions import SETS, BirdQuestion, question_set
from evaluation.scoring import score
from loaders.settings import PROJECT_ROOT, readonly_dsn

CONFIGS = ("agent", "agent-noexplore", "oneshot")
RESULTS_DIR = PROJECT_ROOT / "evaluation" / "results"
DEFAULT_WAIT_S = 20.0
MAX_WAIT_S = 90.0
MAX_WAITS = 10  # per question

type Sleep = Callable[[float], Awaitable[None]]


class AnswerLine(BaseModel):
    question_id: int
    db_id: str
    difficulty: str
    config: str
    model: str
    status: str  # answered, failed (the agent gave up) or error (the run itself failed)
    sql: str | None = None
    ex: int = 0
    error: str | None = None
    gold_error: str | None = None
    stats: RunStats = RunStats()
    seconds: float = 0.0


class RunSummary(BaseModel):
    asked: int = 0
    skipped: int = 0
    stopped: str | None = None  # why the run stopped before the end


def results_path(set_name: str, config: str, model: str) -> Path:
    slug = model.replace(":", "_").replace("/", "_")
    return RESULTS_DIR / set_name / config / slug / "answers.jsonl"


def read_jsonl[L: BaseModel](path: Path, model: type[L]) -> list[L]:
    """The lines written so far; a last line cut by a crash is removed from the file."""
    if not path.exists():
        return []
    text = path.read_text(encoding="utf-8")
    if text and not text.endswith("\n"):
        text = text[: text.rfind("\n") + 1]
        path.write_text(text, encoding="utf-8")
    lines = []
    for raw in text.splitlines():
        try:
            lines.append(model.model_validate_json(raw))
        except ValidationError:
            continue
    return lines


def read_lines(path: Path) -> list[AnswerLine]:
    return read_jsonl(path, AnswerLine)


def drop_errors(path: Path) -> int:
    """Remove the lines whose run failed (status "error"), so they are asked again."""
    lines = read_lines(path)
    kept = [line for line in lines if line.status != "error"]
    path.write_text("".join(line.model_dump_json() + "\n" for line in kept), encoding="utf-8")
    return len(lines) - len(kept)


def _wait_for(error: BaseException) -> float:
    limit = rate_limit_error(error)
    header = limit.response.headers.get("retry-after") if limit is not None else None
    try:
        seconds = float(header) if header else DEFAULT_WAIT_S
    except ValueError:
        seconds = DEFAULT_WAIT_S
    return min(seconds, MAX_WAIT_S)


class LimitReached(Exception):
    """A daily limit, or a per-minute limit that came back MAX_WAITS times: the run stops."""


async def retrying[T](
    call: Callable[[], Awaitable[T]],
    *,
    sleep: Sleep = asyncio.sleep,
    log: Callable[[str], None] = lambda text: None,
) -> tuple[T, float]:
    """The call's result and the seconds its last try took. After a per-minute limit, wait
    and try again; other errors are raised as they are."""
    for waits in range(MAX_WAITS + 1):
        started = time.perf_counter()
        try:
            return await call(), time.perf_counter() - started
        except Exception as error:
            kind = rate_limit_kind(error)
            if kind == "minute" and waits < MAX_WAITS:
                seconds = _wait_for(error)
                log(f"  per-minute limit: waiting {seconds:.0f} s")
                await sleep(seconds)
                continue
            if kind is not None:
                name = "daily" if kind == "day" else "per-minute"
                raise LimitReached(f"{name} limit reached") from error
            raise
    raise AssertionError("unreachable")


async def _answer(
    question: BirdQuestion,
    *,
    config: str,
    models: Sequence[BaseChatModel],
    db: Database,
    conn: psycopg.Connection,
    schemas: dict[str, str],
) -> tuple[str | None, str, RunStats]:
    if config == "oneshot":
        if question.db_id not in schemas:
            schemas[question.db_id] = await asyncio.to_thread(bird_schema, conn, question.db_id)
        prompt = oneshot_prompt(schemas[question.db_id], question.question, question.evidence)
        sql, stats = await answer_oneshot(with_rotation(models), prompt)
        return sql, "answered", stats
    context = AgentContext(models=models, db=db, mode="bench", explore=config == "agent")
    answer = await ask(
        build_graph(),
        question.question,
        context=context,
        thread_id=f"q{question.question_id}",
        scope=question.db_id,
        evidence=question.evidence or None,
    )
    assert isinstance(answer, AgentAnswer)  # bench mode never asks for a clarification
    return answer.sql, answer.status, answer.stats


async def run_questions(
    questions: Sequence[BirdQuestion],
    *,
    config: str,
    model_name: str,
    models: Sequence[BaseChatModel],
    db: Database,
    conn: psycopg.Connection,
    out_path: Path,
    sleep: Sleep = asyncio.sleep,
    log: Callable[[str], None] = lambda text: None,
) -> RunSummary:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    done = {line.question_id for line in read_lines(out_path)}
    summary = RunSummary()
    schemas: dict[str, str] = {}
    for question in questions:
        if question.question_id in done:
            summary.skipped += 1
            continue
        line = AnswerLine(
            question_id=question.question_id,
            db_id=question.db_id,
            difficulty=question.difficulty,
            config=config,
            model=model_name,
            status="error",
        )
        call = partial(
            _answer, question, config=config, models=models, db=db, conn=conn, schemas=schemas
        )
        try:
            (sql, status, stats), seconds = await retrying(call, sleep=sleep, log=log)
        except LimitReached as stop:
            summary.stopped = str(stop)
            return summary
        except Exception as error:
            line.error = f"{type(error).__name__}: {error}"[:500]
        else:
            result = await asyncio.to_thread(score, conn, sql, question.sql)
            line = line.model_copy(
                update={
                    "status": status,
                    "sql": sql,
                    "ex": result.ex,
                    "error": result.error,
                    "gold_error": result.gold_error,
                    "stats": stats,
                    "seconds": round(seconds, 3),
                }
            )
        with out_path.open("a", encoding="utf-8") as out:
            out.write(line.model_dump_json() + "\n")
        summary.asked += 1
        log(
            f"  q{question.question_id} {line.db_id}: {line.status}, EX {line.ex}, {line.seconds} s"
        )
    return summary


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m evaluation.run", description="Evaluate one configuration on BIRD."
    )
    parser.add_argument("--config", choices=CONFIGS, required=True)
    parser.add_argument("--model", required=True, help="provider:model")
    parser.add_argument("--set", dest="set_name", choices=SETS, default="subset100")
    parser.add_argument("--limit", type=int, help="only the first N questions of the set")
    parser.add_argument(
        "--retry-errors", action="store_true", help="ask again the questions whose run failed"
    )
    parser.add_argument("--database", default="bird")
    return parser.parse_args(argv)


async def _main(args: argparse.Namespace) -> int:
    from evaluation.report import log_results

    questions = question_set(args.set_name)[: args.limit]
    out_path = results_path(args.set_name, args.config, args.model)
    if args.retry_errors and out_path.exists():
        print(f"{drop_errors(out_path)} failed runs will be asked again")
    models = build_models(args.model)
    print(f"{args.config} on {args.set_name} ({len(questions)} questions) with {args.model}")
    async with open_database(server_connection(args.database)) as db:
        with psycopg.connect(readonly_dsn(args.database), autocommit=True) as conn:
            summary = await run_questions(
                questions,
                config=args.config,
                model_name=args.model,
                models=models,
                db=db,
                conn=conn,
                out_path=out_path,
                log=print,
            )
    print(f"asked {summary.asked}, already done {summary.skipped}")
    if summary.stopped:
        print(f"stopped: {summary.stopped}; run the same command again to resume")
        return 3
    done = {line.question_id for line in read_lines(out_path)}
    if args.limit is None and done >= {question.question_id for question in questions}:
        run_id = log_results(out_path, set_name=args.set_name)
        print(f"logged in MLflow: run {run_id}")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    from dotenv import load_dotenv

    load_dotenv(PROJECT_ROOT / ".env")
    os.environ.setdefault("MLFLOW_ALLOW_FILE_STORE", "true")
    return asyncio.run(_main(parse_args(argv)))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    sys.exit(main())
