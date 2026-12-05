"""The BIRD Mini-Dev PostgreSQL questions, and the fixed subsets every comparison uses.

subset100 is drawn once with a fixed seed and saved in subset100.json (versioned). quick30,
for the quick test of the local models, is drawn inside subset100 with the same rule.
"""

from __future__ import annotations

import json
import random
from collections import defaultdict
from collections.abc import Hashable, Mapping, Sequence
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from loaders.bird import QUESTIONS_FILE as _QUESTIONS_MEMBER
from loaders.bird import RAW_DIR

QUESTIONS_FILE = RAW_DIR / _QUESTIONS_MEMBER
SUBSET_FILE = Path(__file__).with_name("subset100.json")
SEED = 1024  # "Mini-Dev 1024", the revision of the questions
SETS = ("subset100", "quick30", "all500")


class BirdQuestion(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    question_id: int
    db_id: str
    question: str
    evidence: str = ""
    sql: str = Field(alias="SQL")
    difficulty: str


def load_questions(path: Path = QUESTIONS_FILE) -> list[BirdQuestion]:
    with path.open(encoding="utf-8") as lines:
        return [BirdQuestion.model_validate_json(line) for line in lines if line.strip()]


def allocation[K: Hashable](sizes: Mapping[K, int], size: int) -> dict[K, int]:
    """Share size seats among groups in proportion to their sizes (largest remainders).

    Ties between equal remainders go to the group that comes first in sorted order.
    """
    total = sum(sizes.values())
    shares = {key: size * count / total for key, count in sizes.items()}
    seats = {key: int(share) for key, share in shares.items()}
    left = size - sum(seats.values())
    by_remainder = sorted(sorted(shares), key=lambda key: shares[key] - seats[key], reverse=True)
    for key in by_remainder[:left]:
        seats[key] += 1
    return seats


def stratified_sample(questions: Sequence[BirdQuestion], size: int, seed: int) -> list[int]:
    """size question ids, spread over (database, difficulty) like the questions given."""
    groups: dict[tuple[str, str], list[int]] = defaultdict(list)
    for question in questions:
        groups[(question.db_id, question.difficulty)].append(question.question_id)
    seats = allocation({key: len(ids) for key, ids in groups.items()}, size)
    rng = random.Random(seed)
    chosen: list[int] = []
    for key in sorted(groups):
        chosen += rng.sample(sorted(groups[key]), seats[key])
    return sorted(chosen)


def question_set(name: str, questions: Sequence[BirdQuestion] | None = None) -> list[BirdQuestion]:
    if name not in SETS:
        raise ValueError(f"unknown question set {name!r}; expected one of {', '.join(SETS)}")
    questions = list(questions) if questions is not None else load_questions()
    if name == "all500":
        return questions
    saved = json.loads(SUBSET_FILE.read_text(encoding="utf-8"))
    wanted = set(saved["question_ids"])
    subset = [question for question in questions if question.question_id in wanted]
    if name == "subset100":
        return subset
    quick = set(stratified_sample(subset, 30, seed=SEED))
    return [question for question in subset if question.question_id in quick]


def write_subset(path: Path = SUBSET_FILE) -> list[int]:
    """Draw subset100 and save it; run once, then the file is versioned."""
    ids = stratified_sample(load_questions(), 100, seed=SEED)
    path.write_text(json.dumps({"seed": SEED, "question_ids": ids}, indent=1) + "\n", "utf-8")
    return ids


if __name__ == "__main__":
    print(f"{len(write_subset())} question ids written to {SUBSET_FILE.name}")
