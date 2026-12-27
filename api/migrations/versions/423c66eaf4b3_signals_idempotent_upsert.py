"""Phase E: unique index for idempotent signal upserts

`worker.tasks.detect_signals` re-runs `WindowSignalDetector.detect` for the
same story and the same event-time window on every call (the beat task
`detect_signals_all` re-checks active stories every 10 minutes, and a burst
of new items can trigger more than one detection for the same story within
one debounce period's edge). Re-running detection for the same
(story, signal type, window) must update the existing `signals` row, not
insert a duplicate — this unique index is what `ON CONFLICT
(story_id, type, window_start) DO UPDATE` in
`worker/src/worker/tasks/stories.py` relies on.

Revision ID: 423c66eaf4b3
Revises: 693eab4009cc
Create Date: 2026-12-27 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "423c66eaf4b3"
down_revision: Union[str, Sequence[str], None] = "693eab4009cc"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_index(
        "ux_signals_story_type_window_start",
        "signals",
        ["story_id", "type", "window_start"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index("ux_signals_story_type_window_start", table_name="signals")
