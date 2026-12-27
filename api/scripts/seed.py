"""`make seed`: loads the gazetteer, sources and synthetic items — the data
every phase's real pipeline (ingestion replay, enrichment, and, from Phase E,
real story/signal detection) needs to run against.

`make seed-demo` (equivalently: this script run with `SEED_PLANTED=1`) also
hand-plants two demo stories with a signal and an alert each (the rumour
story in Anand, the tension story in Rajkot), exactly as `make seed` used to
unconditionally do before Phase E. Planting is now optional because, once
Phase E's real `StoryDetector`/`SignalDetector` are wired into
`worker.tasks.enrich_item`, replaying `fixtures/synthetic_items.jsonl`
through the real pipeline produces its own stories/signals for those same
items — the hand-planted rows would otherwise sit alongside and be mistaken
for real detector output. Suites that specifically exercise the dashboard's
review flow against a known demo alert (see `web/e2e/review-flow.spec.ts`,
`smoke.spec.ts`, `a11y.spec.ts`) still need the planted rows and use
`make seed-demo`.

Idempotent: every row's id is derived deterministically from its natural key
(uuid5), and every insert uses ON CONFLICT DO NOTHING, so re-running this
script against an already-seeded database is a safe no-op.
"""

from __future__ import annotations

import asyncio
import csv
import hashlib
import json
import os
from datetime import UTC, datetime
from pathlib import Path
from uuid import NAMESPACE_URL, UUID, uuid5

from api.db.session import get_sessionmaker
from api.models.alert import Alert
from api.models.gazetteer import GazetteerEntry
from api.models.raw_item import RawItem
from api.models.signal import Signal
from api.models.source import Source
from api.models.story import Story, StoryItem
from contracts.fakes import FakeEmbedder
from geoalchemy2.shape import from_shape
from shapely.geometry import Point
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

REPO_ROOT = Path(__file__).resolve().parents[2]
GAZETTEER_CSV = REPO_ROOT / "fixtures" / "gazetteer_gujarat.csv"
ITEMS_JSONL = REPO_ROOT / "fixtures" / "synthetic_items.jsonl"

# external_id ranges the fixture generator assigned to each planted story
# (see fixtures/README.md); everything else is routine chatter.
# Corrected during Wave 1 integration: the generator's rumour loop actually
# emitted 47 items (46 hourly + the denial), not 48, so the true boundary is
# one earlier than originally documented — see docs/DECISIONS.md P0-005 and
# docs/COORDINATION.md for how this was found (the real geocoder in Phase B
# linked a Rajkot market-dispute item into the rumour story) and verified.
RUMOUR_EXTERNAL_IDS = {f"syn-{n:04d}" for n in range(1, 48)}
TENSION_EXTERNAL_IDS = {f"syn-{n:04d}" for n in range(48, 65)}

ANAND = (72.9289, 22.5645)  # (lon, lat)
RAJKOT = (70.8022, 22.3039)


def source_id_for(source_type: str, source_name: str) -> UUID:
    return uuid5(NAMESPACE_URL, f"tremor:fake-source:{source_type}:{source_name}")


def item_id_for(source_name: str, external_id: str) -> UUID:
    return uuid5(NAMESPACE_URL, f"tremor:fake-item:{source_name}:{external_id}")


def content_hash_for(source_name: str, external_id: str, text: str) -> str:
    return hashlib.sha256(f"{source_name}:{external_id}:{text}".encode()).hexdigest()


def handle_hash_for(handle: str) -> str:
    return hashlib.sha256(f"tremor-fake-salt::{handle}".encode()).hexdigest()


async def seed_gazetteer(session: AsyncSession) -> None:
    rows = []
    with GAZETTEER_CSV.open(encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            aliases = [a for a in row["aliases"].split(";") if a] if row["aliases"] else []
            rows.append(
                {
                    "id": uuid5(NAMESPACE_URL, f"tremor:gazetteer:{row['name']}"),
                    "name": row["name"],
                    "name_hi": row["name_hi"] or None,
                    "name_gu": row["name_gu"] or None,
                    "aliases": aliases,
                    "kind": row["kind"],
                    "district": row["district"] or None,
                    "location": from_shape(
                        Point(float(row["lon"]), float(row["lat"])), srid=4326
                    ),
                }
            )
    stmt = pg_insert(GazetteerEntry).values(rows).on_conflict_do_nothing(index_elements=["id"])
    await session.execute(stmt)
    print(f"gazetteer: upserted {len(rows)} places")


def _load_fixture_rows() -> list[dict[str, str]]:
    rows = []
    with ITEMS_JSONL.open(encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


async def seed_sources_and_items(session: AsyncSession) -> dict[str, UUID]:
    fixture_rows = _load_fixture_rows()

    sources_by_key: dict[tuple[str, str], dict[str, object]] = {}
    item_rows: list[dict[str, object]] = []
    item_ids_by_external_id: dict[str, UUID] = {}

    for row in fixture_rows:
        source_type = row["source_type"]
        source_name = row["source_name"]
        key = (source_type, source_name)
        if key not in sources_by_key:
            sources_by_key[key] = {
                "id": source_id_for(source_type, source_name),
                "type": source_type,
                "name": source_name,
                "language_hint": None,
                "active": True,
            }

        item_id = item_id_for(source_name, row["external_id"])
        item_ids_by_external_id[row["external_id"]] = item_id
        published_at = datetime.fromisoformat(row["published_at"])
        item_rows.append(
            {
                "id": item_id,
                "source_id": sources_by_key[key]["id"],
                "external_id": row["external_id"],
                "url": row.get("url"),
                "author_handle_hash": handle_hash_for(row.get("author_handle") or "anon"),
                "text": row["text"],
                "language": row["language"],
                "published_at": published_at,
                "content_hash": content_hash_for(source_name, row["external_id"], row["text"]),
            }
        )

    await session.execute(
        pg_insert(Source)
        .values(list(sources_by_key.values()))
        .on_conflict_do_nothing(index_elements=["id"])
    )
    await session.execute(
        pg_insert(RawItem).values(item_rows).on_conflict_do_nothing(index_elements=["id"])
    )
    print(f"sources: upserted {len(sources_by_key)}; raw_items: upserted {len(item_rows)}")
    return item_ids_by_external_id


async def seed_fixture_alerts(
    session: AsyncSession, item_ids_by_external_id: dict[str, UUID]
) -> None:
    embedder = FakeEmbedder()
    fixture_rows = {row["external_id"]: row for row in _load_fixture_rows()}

    await _seed_planted_story(
        session,
        story_key="tremor:story:rumour-water-anand",
        title="Water contamination rumour spreading from Anand",
        summary=(
            "An unconfirmed claim that the municipal water supply was contaminated began in "
            "Anand and spread to Vadodara, Nadiad and Bharuch within about a day. The Anand "
            "Municipal Corporation later issued a statement saying routine testing found no "
            "contamination."
        ),
        embedder=embedder,
        area=ANAND,
        district="Anand",
        external_ids=RUMOUR_EXTERNAL_IDS,
        fixture_rows=fixture_rows,
        item_ids_by_external_id=item_ids_by_external_id,
        signal_type="spike",
        signal_score=0.9,
        alert_category="rumour",
        alert_severity="high",
        alert_risk_score=0.78,
        evidence=[
            {
                "source": "Anand Municipal Corporation statement",
                "url": None,
                "snippet": (
                    "Routine testing today found no contamination in the municipal water "
                    "supply; the claims circulating online are unconfirmed."
                ),
                "supports": False,
                "retrieved_at": datetime.now(UTC).isoformat(),
            }
        ],
    )

    await _seed_planted_story(
        session,
        story_key="tremor:story:tension-rajkot-market",
        title="Market vendor dispute escalating in Rajkot",
        summary=(
            "A dispute between vendor groups over stall placement at Rajkot's main market "
            "escalated over several hours, with reports of a shoving match and police "
            "deployed to the area."
        ),
        embedder=embedder,
        area=RAJKOT,
        district="Rajkot",
        external_ids=TENSION_EXTERNAL_IDS,
        fixture_rows=fixture_rows,
        item_ids_by_external_id=item_ids_by_external_id,
        signal_type="provocative_language",
        signal_score=0.7,
        alert_category="tension",
        alert_severity="medium",
        alert_risk_score=0.55,
        evidence=[],
    )


async def _seed_planted_story(
    session: AsyncSession,
    *,
    story_key: str,
    title: str,
    summary: str,
    embedder: FakeEmbedder,
    area: tuple[float, float],
    district: str,
    external_ids: set[str],
    fixture_rows: dict[str, dict[str, str]],
    item_ids_by_external_id: dict[str, UUID],
    signal_type: str,
    signal_score: float,
    alert_category: str,
    alert_severity: str,
    alert_risk_score: float,
    evidence: list[dict[str, object]],
) -> None:
    story_id = uuid5(NAMESPACE_URL, story_key)
    story_item_ids = [
        item_ids_by_external_id[eid] for eid in external_ids if eid in item_ids_by_external_id
    ]
    published_ats = [
        datetime.fromisoformat(fixture_rows[eid]["published_at"])
        for eid in external_ids
        if eid in fixture_rows
    ]
    first_seen, last_seen = min(published_ats), max(published_ats)
    centroid = await embedder.embed(summary)

    await session.execute(
        pg_insert(Story)
        .values(
            id=story_id,
            title=title,
            summary=summary,
            centroid=centroid,
            area=from_shape(Point(*area), srid=4326),
            district=district,
            first_seen=first_seen,
            last_seen=last_seen,
            item_count=len(story_item_ids),
        )
        .on_conflict_do_nothing(index_elements=["id"])
    )

    if story_item_ids:
        await session.execute(
            pg_insert(StoryItem)
            .values([{"story_id": story_id, "item_id": item_id} for item_id in story_item_ids])
            .on_conflict_do_nothing(index_elements=["story_id", "item_id"])
        )

    signal_id = uuid5(NAMESPACE_URL, f"{story_key}:signal:{signal_type}")
    await session.execute(
        pg_insert(Signal)
        .values(
            id=signal_id,
            story_id=story_id,
            type=signal_type,
            score=signal_score,
            window_start=first_seen,
            window_end=last_seen,
            details={"item_count": len(story_item_ids)},
        )
        .on_conflict_do_nothing(index_elements=["id"])
    )

    alert_id = uuid5(NAMESPACE_URL, f"{story_key}:alert")
    await session.execute(
        pg_insert(Alert)
        .values(
            id=alert_id,
            story_id=story_id,
            risk_score=alert_risk_score,
            severity=alert_severity,
            category=alert_category,
            status="pending",
            reasoning=[
                {
                    "agent": "seed-fixture",
                    "action": "planted_for_demo",
                    "input": {},
                    "output": {"item_count": len(story_item_ids)},
                    "timestamp": last_seen.isoformat(),
                }
            ],
            evidence=evidence,
        )
        .on_conflict_do_nothing(index_elements=["id"])
    )
    print(f"seeded story '{title}' ({len(story_item_ids)} items) + its signal and alert")


def _seed_planted_enabled() -> bool:
    return os.environ.get("SEED_PLANTED", "").strip().lower() in {"1", "true", "yes"}


async def main() -> None:
    plant_demo = _seed_planted_enabled()
    async with get_sessionmaker()() as session:
        await seed_gazetteer(session)
        item_ids_by_external_id = await seed_sources_and_items(session)
        if plant_demo:
            await seed_fixture_alerts(session, item_ids_by_external_id)
        else:
            print("skipping hand-planted stories/signals/alerts (set SEED_PLANTED=1 to load them)")
        await session.commit()
    print("done")


if __name__ == "__main__":
    asyncio.run(main())
