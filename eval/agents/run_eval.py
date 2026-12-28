"""Evaluates the real Phase F verification agents against
`fixtures/reference_articles_synthetic.jsonl` and `make seed-demo`'s two
planted stories (rumour in Anand, tension in Rajkot), plus a handful of
in-memory "background" stories built from ordinary chatter in
`fixtures/synthetic_items.jsonl`.

Runs the real `agents.graph.run_verification` LangGraph **in-process** (no
Celery, no writes to `alerts`/`verification_runs` — same "measure, don't
write" convention `eval/stories/run_eval.py` uses), twice:

1. With the **scripted fake LLM** (`fixtures/llm_scripts/`), always — this is
   what CI exercises (`LLM=fake`, the default).
2. With a **real model**, only if one is reachable (a quick probe of
   `LLM_PROVIDER_MODEL`, default a local Ollama server). If none is
   reachable, the report says so plainly and gives the exact command to run
   one, rather than inventing results.

Writes `eval/agents/report.md`. Usage: `make eval-agents` (requires a running
Postgres seeded with `make seed-demo`, so the two planted stories/signals
exist to read).

**This is a synthetic check of behaviour (do the agents classify/score/alert
the way they're supposed to on invented data), not a measure of real-world
accuracy** — that is Phase H's job.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

from agents.config import get_settings
from agents.db import create_scoped_sessionmaker
from agents.evidence import ReferenceEvidenceSearch
from agents.graph import run_verification
from agents.llm import AgentLLMClient, LiteLLMClient, ScriptedLLMClient
from contracts.models import AlertCandidate, RawItem, Signal, Story
from detection.escalation import compute_escalation_score
from enrichment.enricher import build_embedder
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from worker.tasks.verify import _embed_references_backfill_async

REPO_ROOT = Path(__file__).resolve().parents[2]
REFERENCE_FIXTURE = REPO_ROOT / "fixtures" / "reference_articles_synthetic.jsonl"
ITEMS_FIXTURE = REPO_ROOT / "fixtures" / "synthetic_items.jsonl"
DEFAULT_SCRIPT = REPO_ROOT / "fixtures" / "llm_scripts" / "default_fake.json"
REPORT_PATH = Path(__file__).resolve().parent / "report.md"

# Same deterministic story keys api/scripts/seed.py uses for `make seed-demo`'s
# two planted stories.
RUMOUR_STORY_ID = uuid5(NAMESPACE_URL, "tremor:story:rumour-water-anand")
TENSION_STORY_ID = uuid5(NAMESPACE_URL, "tremor:story:tension-rajkot-market")

# A handful of ordinary (non-planted) fixture items, used as in-memory
# "background story" stand-ins — eval/stories/run_eval.py's real clustering
# isn't a prerequisite for this phase's eval, so these are built directly
# rather than depending on it having been run.
BACKGROUND_EXTERNAL_IDS = ["syn-0065", "syn-0103", "syn-0075"]


@dataclass
class StoryContext:
    label: str
    story: Story
    raw_items: list[RawItem]
    item_embeddings: dict[str, list[float]]
    signals: list[Signal]
    escalation_score: float


async def _load_reference_articles(session: AsyncSession) -> None:
    rows = [
        json.loads(line)
        for line in REFERENCE_FIXTURE.read_text(encoding="utf-8").splitlines()
        if line
    ]
    for row in rows:
        source_id = uuid5(NAMESPACE_URL, f"tremor:eval-agents-source:{row['source_name']}")
        await session.execute(
            text(
                "INSERT INTO sources (id, type, name, active, config) VALUES "
                "(:id, :type, :name, true, CAST(:config AS jsonb)) "
                "ON CONFLICT (id) DO NOTHING"
            ),
            {
                "id": source_id,
                "type": row["source_type"],
                "name": row["source_name"],
                "config": json.dumps({"role": "reference"}),
            },
        )
        content_hash = hashlib.sha256(f"eval-agents:{row['url']}".encode()).hexdigest()
        await session.execute(
            text(
                "INSERT INTO reference_articles "
                "(id, source_id, url, title, summary, language, published_at, "
                "content_hash, claims) VALUES "
                "(:id, :source_id, :url, :title, :summary, :language, :published_at, "
                ":content_hash, :claims) ON CONFLICT (content_hash) DO NOTHING"
            ),
            {
                "id": uuid4(),
                "source_id": source_id,
                "url": row["url"],
                "title": row["title"],
                "summary": row["summary"],
                "language": row["language"],
                "published_at": datetime.fromisoformat(row["published_at"]),
                "content_hash": content_hash,
                "claims": row.get("claims", []),
            },
        )
    await session.commit()


async def _load_planted_story(
    session: AsyncSession, story_id: UUID, label: str
) -> StoryContext | None:
    row = (
        await session.execute(
            text(
                "SELECT id, title, summary, centroid::text AS centroid_text, district, "
                "first_seen, last_seen, item_count FROM stories WHERE id = :id"
            ),
            {"id": story_id},
        )
    ).mappings().first()
    if row is None:
        return None
    centroid = [float(x) for x in row["centroid_text"].strip("[]").split(",") if x]
    story = Story(
        id=row["id"],
        title=row["title"],
        summary=row["summary"],
        centroid=centroid,
        district=row["district"],
        first_seen=row["first_seen"],
        last_seen=row["last_seen"],
        item_count=row["item_count"],
    )
    signals_rows = (
        await session.execute(
            text(
                "SELECT id, story_id, type, score, window_start, window_end, details "
                "FROM signals WHERE story_id = :id"
            ),
            {"id": story_id},
        )
    ).mappings().all()
    signals = [Signal(**dict(r)) for r in signals_rows]

    item_rows = (
        await session.execute(
            text(
                "SELECT r.id, r.source_id, r.external_id, r.url, r.author_handle_hash, r.text, "
                "r.language, r.published_at, r.collected_at, r.content_hash "
                "FROM story_items si JOIN raw_items r ON r.id = si.item_id "
                "WHERE si.story_id = :id"
            ),
            {"id": story_id},
        )
    ).mappings().all()
    raw_items = [RawItem(**dict(r)) for r in item_rows]
    escalation_score = compute_escalation_score(signals)
    return StoryContext(label, story, raw_items, {}, signals, escalation_score)


async def _load_background_stories(session: AsyncSession) -> list[StoryContext]:
    rows = [
        json.loads(line)
        for line in ITEMS_FIXTURE.read_text(encoding="utf-8").splitlines()
        if line
    ]
    by_external_id = {row["external_id"]: row for row in rows}
    contexts = []
    for external_id in BACKGROUND_EXTERNAL_IDS:
        row = by_external_id.get(external_id)
        if row is None:
            continue
        item_row = (
            await session.execute(
                text(
                    "SELECT id, source_id, external_id, url, author_handle_hash, text, "
                    "language, published_at, collected_at, content_hash FROM raw_items "
                    "WHERE external_id = :ext"
                ),
                {"ext": external_id},
            )
        ).mappings().first()
        if item_row is None:
            continue
        raw_item = RawItem(**dict(item_row))
        story = Story(
            id=uuid4(),
            title=row["text"][:80],
            summary=row["text"],
            centroid=[0.0] * 1024,
            first_seen=raw_item.published_at,
            last_seen=raw_item.published_at,
            item_count=1,
        )
        contexts.append(
            StoryContext(f"background: {external_id}", story, [raw_item], {}, [], 0.0)
        )
    return contexts


async def _ollama_reachable(model_string: str) -> bool:
    if not model_string.startswith("ollama"):
        return False
    try:
        import httpx

        async with httpx.AsyncClient(timeout=1.5) as client:
            response = await client.get("http://localhost:11434/api/tags")
            return response.status_code == 200
    except Exception:  # noqa: BLE001 - any failure means "not reachable"
        return False


async def _run_pass(
    contexts: list[StoryContext],
    llm_client: AgentLLMClient,
    evidence_search: ReferenceEvidenceSearch,
) -> list[tuple[StoryContext, AlertCandidate, str]]:
    settings = get_settings()
    results = []
    for ctx in contexts:
        candidate = await run_verification(
            ctx.story,
            raw_items=ctx.raw_items,
            signals=ctx.signals,
            escalation_score=ctx.escalation_score,
            item_embeddings=ctx.item_embeddings,
            districts=[ctx.story.district] if ctx.story.district else [],
            llm_client=llm_client,
            evidence_search=evidence_search,
        )
        outcome = "alert" if candidate.risk_score >= settings.alert_min_risk else "dropped"
        results.append((ctx, candidate, outcome))
    return results


def _format_evidence(candidate: AlertCandidate) -> str:
    if not candidate.evidence:
        return "none"
    parts = []
    for item in candidate.evidence:
        if item.supports is False:
            verdict = "contradicts"
        elif item.supports is True:
            verdict = "supports"
        else:
            verdict = "unclear"
        parts.append(f"{item.source} ({verdict})")
    return "; ".join(parts)


def _format_row(ctx: StoryContext, candidate: AlertCandidate, outcome: str, model: str) -> str:
    return (
        f"| {ctx.label} | {model} | {outcome} | {candidate.category} | {candidate.severity} | "
        f"{candidate.risk_score} | {_format_evidence(candidate)} |"
    )


async def main() -> None:
    settings = get_settings()
    engine_url = settings.database_url
    engine, sessionmaker = create_scoped_sessionmaker(engine_url)

    async with sessionmaker() as session:
        await _load_reference_articles(session)

    await _embed_references_backfill_async(limit=500)

    async with sessionmaker() as session:
        rumour_ctx = await _load_planted_story(
            session, RUMOUR_STORY_ID, "planted rumour (Anand)"
        )
        tension_ctx = await _load_planted_story(
            session, TENSION_STORY_ID, "planted tension (Rajkot)"
        )
        background_ctxs = await _load_background_stories(session)

    contexts = [c for c in (rumour_ctx, tension_ctx) if c is not None] + background_ctxs
    if rumour_ctx is None or tension_ctx is None:
        print(
            "WARNING: planted stories not found — run `make seed-demo` first. "
            "Continuing with whatever stories were found."
        )

    embedder = build_embedder()
    evidence_search = ReferenceEvidenceSearch(embedder, database_url=engine_url)

    fake_llm = ScriptedLLMClient([DEFAULT_SCRIPT])
    fake_results = await _run_pass(contexts, fake_llm, evidence_search)

    real_model_line: str
    real_results: list[tuple[StoryContext, AlertCandidate, str]] = []
    if await _ollama_reachable(settings.llm_provider_model):
        real_llm = LiteLLMClient(settings)
        real_results = await _run_pass(contexts, real_llm, evidence_search)
        real_model_line = settings.llm_provider_model
    else:
        real_model_line = (
            f"none reachable — needs owner run: `LLM=real "
            f"LLM_PROVIDER_MODEL={settings.llm_provider_model} make eval-agents` (requires a "
            "local Ollama server with that model pulled, or a reachable provider + API key "
            "via LLM_PROVIDER_MODEL/env)"
        )

    lines = [
        "# Phase F verification agents evaluation",
        "",
        f"Date: {datetime.now(UTC).date().isoformat()}",
        "",
        "This is a synthetic check of agent *behaviour* (classification, scoring, evidence "
        "handling) against invented fixtures — it is not a measure of real-world accuracy. "
        "That is Phase H's job.",
        "",
        f"Real model: {real_model_line}",
        "",
        "Note on the evidence column: `fixtures/reference_articles_synthetic.jsonl` has only "
        "6 rows, and the vector half of the hybrid search has no relevance floor (it always "
        "returns its top-k candidates), so every story's evidence list includes the whole "
        "fixture — most entries are correctly marked `unclear` (irrelevant to that story's "
        "claim); what matters is which single item gets `contradicts`/`supports`.",
        "",
        "## Scripted fake LLM (deterministic, used in CI)",
        "",
        "| Story | Model | Outcome | Category | Severity | Risk | Evidence found (verdicts) |",
        "|---|---|---|---|---|---|---|",
    ]
    for ctx, candidate, outcome in fake_results:
        lines.append(_format_row(ctx, candidate, outcome, "scripted-fake"))

    lines += [
        "",
        "### LLM calls / cost (scripted fake — always $0)",
        "",
        f"Total calls: {len(fake_llm.calls)}; total cost: ${fake_llm.total_cost_usd:.4f}",
        "",
    ]

    if real_results:
        lines += [
            "## Real model run",
            "",
            "| Story | Model | Outcome | Category | Severity | Risk | Evidence found (verdicts) |",
            "|---|---|---|---|---|---|---|",
        ]
        for ctx, candidate, outcome in real_results:
            lines.append(_format_row(ctx, candidate, outcome, real_model_line))
        lines.append("")

    REPORT_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"wrote {REPORT_PATH}")
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
