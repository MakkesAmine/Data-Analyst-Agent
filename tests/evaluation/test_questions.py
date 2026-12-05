"""Tests for the BIRD questions and the fixed subsets.

The allocation tests use small invented groups. The last tests read the real questions file
downloaded in phase 1, and are skipped when it is missing.
"""

import json
from collections import Counter

import pytest

from evaluation.questions import (
    QUESTIONS_FILE,
    SUBSET_FILE,
    BirdQuestion,
    allocation,
    load_questions,
    question_set,
    stratified_sample,
)


def make_questions(sizes: dict[tuple[str, str], int]) -> list[BirdQuestion]:
    questions, number = [], 0
    for (db_id, difficulty), size in sizes.items():
        for _ in range(size):
            questions.append(
                BirdQuestion(
                    question_id=number,
                    db_id=db_id,
                    question=f"q{number}",
                    evidence="",
                    SQL="SELECT 1",
                    difficulty=difficulty,
                )
            )
            number += 1
    return questions


def test_allocation_uses_the_largest_remainders():
    # Exact shares 3.5, 1.0 and 0.5: the seat left goes to a (0.5, first by name before c).
    assert allocation({"a": 7, "b": 2, "c": 1}, 5) == {"a": 4, "b": 1, "c": 0}
    # 92.0, 6.4 and 1.6: the seat left goes to the largest remainder, z.
    assert sum(allocation({"x": 460, "y": 32, "z": 8}, 100).values()) == 100
    assert allocation({"x": 460, "y": 32, "z": 8}, 100) == {"x": 92, "y": 6, "z": 2}


def test_sample_is_stable_and_follows_the_groups():
    questions = make_questions({("db1", "simple"): 6, ("db1", "hard"): 12, ("db2", "hard"): 2})
    first = stratified_sample(questions, 10, seed=7)
    assert first == stratified_sample(questions, 10, seed=7)
    assert first != stratified_sample(questions, 10, seed=8)
    assert first == sorted(set(first))
    by_group = Counter((q.db_id, q.difficulty) for q in questions if q.question_id in set(first))
    assert by_group == {("db1", "simple"): 3, ("db1", "hard"): 6, ("db2", "hard"): 1}


def test_bird_question_reads_the_file_format():
    line = {
        "question_id": 3,
        "db_id": "superhero",
        "question": "How many heroes?",
        "evidence": "",
        "SQL": "SELECT count(*) FROM superhero",
        "difficulty": "simple",
    }
    question = BirdQuestion.model_validate_json(json.dumps(line))
    assert (question.sql, question.evidence) == ("SELECT count(*) FROM superhero", "")


needs_file = pytest.mark.skipif(not QUESTIONS_FILE.exists(), reason="BIRD questions not downloaded")


@needs_file
def test_versioned_subset_is_the_seeded_draw():
    questions = load_questions()
    assert len(questions) == 500
    saved = json.loads(SUBSET_FILE.read_text(encoding="utf-8"))
    assert saved["question_ids"] == stratified_sample(questions, 100, seed=saved["seed"])
    assert len(saved["question_ids"]) == 100


@needs_file
def test_quick30_is_inside_subset100():
    subset = {q.question_id for q in question_set("subset100")}
    quick = [q.question_id for q in question_set("quick30")]
    assert len(quick) == 30
    assert set(quick) <= subset
    assert len(question_set("all500")) == 500


def test_unknown_set_is_refused():
    with pytest.raises(ValueError, match="subset100"):
        question_set("everything")
