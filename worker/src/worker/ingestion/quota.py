"""A tiny in-process daily quota tracker for the YouTube connector.

YouTube Data API v3 charges per-call "units" against a fixed daily quota
(default 10,000/day for a new project). This tracks cumulative usage for the
current UTC date and refuses further spend once the configured limit would be
exceeded, so the connector "stops for the day" instead of burning through the
whole quota in one run.

Known limitation (see docs/DECISIONS.md PA-009): this counter lives in process
memory, so it resets if the Celery worker process restarts; it is not a
substitute for Google Cloud Console's own quota dashboard, only a
best-effort guard against one runaway ingest cycle.
"""

from __future__ import annotations

from datetime import UTC, date, datetime


class DailyQuota:
    def __init__(self, *, daily_limit: int) -> None:
        self._daily_limit = daily_limit
        self._date: date = datetime.now(UTC).date()
        self._used = 0

    def _roll_if_new_day(self) -> None:
        today = datetime.now(UTC).date()
        if today != self._date:
            self._date = today
            self._used = 0

    @property
    def used_today(self) -> int:
        self._roll_if_new_day()
        return self._used

    def remaining_today(self) -> int:
        self._roll_if_new_day()
        return max(0, self._daily_limit - self._used)

    def can_spend(self, cost: int) -> bool:
        return self.remaining_today() >= cost

    def spend(self, cost: int) -> None:
        self._roll_if_new_day()
        self._used += cost
