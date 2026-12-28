"""Phase F: one row per `worker.tasks.verify_story` invocation.

Written for every outcome — `alert` (created or updated an `Alert`), `dropped`
(no alert, with `drop_reason`), `error` (the LLM layer failed entirely below
`AGENT_FAILSAFE_ESCALATION`) or `skipped_budget` (`LLM_DAILY_BUDGET_USD`
exhausted) — so every automatic run is auditable even when it produced no
alert. `reasoning`/`evidence` mirror `AlertCandidate`'s shape (one `AgentStep`
per graph node; fact-check verdicts in `evidence[].supports`); `llm_calls` is
one entry per LLM call (model, prompt version, input/output tokens, latency,
cost). An API endpoint and dashboard view for these are Phase G's job, not
this phase's — see docs/AGENTS.md.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from api.db.base import Base
from api.models._enums import verification_outcome_enum


class VerificationRun(Base):
    __tablename__ = "verification_runs"

    id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, primary_key=True, default=uuid.uuid4)
    story_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("stories.id", ondelete="CASCADE"), nullable=False, index=True
    )
    trigger_escalation_score: Mapped[float] = mapped_column(sa.Float, nullable=False)
    started_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, index=True
    )
    finished_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    outcome: Mapped[str] = mapped_column(verification_outcome_enum, nullable=False, index=True)
    alert_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.Uuid, sa.ForeignKey("alerts.id", ondelete="SET NULL")
    )
    risk_score: Mapped[float | None] = mapped_column(sa.Float)
    drop_reason: Mapped[str | None] = mapped_column(sa.Text)
    reasoning: Mapped[list[Any]] = mapped_column(JSONB, nullable=False, default=list)
    evidence: Mapped[list[Any]] = mapped_column(JSONB, nullable=False, default=list)
    llm_calls: Mapped[list[Any]] = mapped_column(JSONB, nullable=False, default=list)
    total_cost_usd: Mapped[float] = mapped_column(sa.Float, nullable=False, default=0.0)
    error: Mapped[str | None] = mapped_column(sa.Text)
