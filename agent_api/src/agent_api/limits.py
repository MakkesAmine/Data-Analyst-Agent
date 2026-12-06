"""The free questions of the public demo: a few per visitor and per day, and a cap for all.

A visitor is whatever string the caller counts for: the id a browser keeps, or an address when
there is none (see get_visitor in api.py). The counts live in memory: a restart gives everyone
their questions back, which is acceptable for a demo. The daily cap is what bounds the cost: a
caller that invents ids can use up the cap, but never more than the cap.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from datetime import UTC, date, datetime

VISITOR_LIMIT_REACHED = (
    "You have asked your {limit} free questions for today. Come back tomorrow, or run the"
    " project on your own computer: it has no limit there."
)
DAILY_CAP_REACHED = (
    "The demo has answered all the questions it can today. Come back tomorrow, or run the"
    " project on your own computer."
)


class LimitReached(Exception):
    """The question is refused; the message is meant for the visitor."""


def _utc_today() -> date:
    return datetime.now(UTC).date()


class DemoLimits:
    def __init__(
        self, *, per_visitor: int, daily_cap: int, today: Callable[[], date] = _utc_today
    ) -> None:
        self.per_visitor = per_visitor
        self.daily_cap = daily_cap
        self._today = today
        self._day = today()
        self._asked: Counter[str] = Counter()

    def _roll_over(self) -> None:
        if (day := self._today()) != self._day:
            self._day, self._asked = day, Counter()

    def remaining(self, visitor: str) -> int:
        self._roll_over()
        if self._asked.total() >= self.daily_cap:
            return 0
        return self.per_visitor - self._asked[visitor]  # take() never counts past the limit

    def take(self, visitor: str) -> int:
        """Counts a question and returns how many the visitor has left today."""
        self._roll_over()
        if self._asked[visitor] >= self.per_visitor:
            raise LimitReached(VISITOR_LIMIT_REACHED.format(limit=self.per_visitor))
        if self._asked.total() >= self.daily_cap:
            raise LimitReached(DAILY_CAP_REACHED)
        self._asked[visitor] += 1
        return self.remaining(visitor)
