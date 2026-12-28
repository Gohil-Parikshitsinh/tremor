"""Evaluates the real Phase E story/signal detection pipeline against the
synthetic fixtures (see docs/CONTRACTS.md / fixtures/README.md).

Replays `fixtures/synthetic_items.jsonl` (200 items, 48h) in **event-time**
order (sorted by `published_at`, not wall-clock arrival) through the real
`enrichment.enricher.RealEnricher` (embeddings + geocoding + inflammatory
score) and the real `detection.stories.EmbeddingStoryDetector` /
`detection.signals.WindowSignalDetector`, entirely in-process (no Celery, no
writes to `stories`/`signals` — a fresh in-memory clustering run), and scores
against the planted ground truth:

  1. Clustering: B-cubed precision/recall/F1 (full 48h and the held-out
     second 24h), and the share of each planted story's items landing in its
     single largest model story.
  2. Signals: which signal types fire on the model story that holds most of
     the rumour/tension items, each one's time-to-first-signal in event
     time, and how many background-chatter model stories got any signal at
     all (false positives).

**Avoiding overfitting the 200 synthetic posts**: `detection.config.Settings`'
defaults were calibrated by hand against only the first 24h of this same
file (see docs/DECISIONS.md PE-001) — this script does not tune anything; it
only measures. Report both the full-48h and second-24h numbers separately,
never only the (less representative) full-run number.

Usage: `make eval-stories` (uses `EMBEDDER`/`TOXICITY_CLASSIFIER` from the
environment, same switches `worker`/`eval/enrichment` use). Clustering
numbers are only meaningful with `EMBEDDER=bge-m3` (the real model); with the
fake embedder every item gets its own story (see fixtures/README.md) and
this script says so instead of reporting B-cubed numbers as if they meant
something.

Requires a running Postgres with the gazetteer seeded (`make seed`): real
geocoding reads the `gazetteer` table.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

from contracts.models import EnrichedItem, RawItem, Story
from detection._math import cosine_similarity
from detection.config import Settings, get_settings
from detection.signals import WindowSignalDetector
from detection.stories import EmbeddingStoryDetector, recompute_title_summary
from enrichment.config import get_settings as get_enrichment_settings
from enrichment.enricher import RealEnricher, build_embedder
from enrichment.geocoder import GazetteerGeocoder
from enrichment.toxicity import get_toxicity_classifier

REPO_ROOT = Path(__file__).resolve().parents[2]
ITEMS_JSONL = REPO_ROOT / "fixtures" / "synthetic_items.jsonl"
REPORT_PATH = Path(__file__).resolve().parent / "report.md"

RUMOUR_EXTERNAL_IDS = {f"syn-{n:04d}" for n in range(1, 48)}
TENSION_EXTERNAL_IDS = {f"syn-{n:04d}" for n in range(48, 65)}


def load_fixture_rows() -> list[dict[str, object]]:
    rows = []
    with ITEMS_JSONL.open(encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def true_cluster(external_id: str) -> str:
    if external_id in RUMOUR_EXTERNAL_IDS:
        return "rumour"
    if external_id in TENSION_EXTERNAL_IDS:
        return "tension"
    return f"bg:{external_id}"  # each background item is its own true cluster


def b_cubed(
    external_ids: list[str], predicted: dict[str, str]
) -> tuple[float, float, float]:
    """Standard B-cubed precision/recall/F1 over the given item subset."""
    truth = {eid: true_cluster(eid) for eid in external_ids}
    precisions = []
    recalls = []
    for eid in external_ids:
        same_pred = [o for o in external_ids if predicted[o] == predicted[eid]]
        same_true = [o for o in external_ids if truth[o] == truth[eid]]
        overlap = len(set(same_pred) & set(same_true))
        precisions.append(overlap / len(same_pred))
        recalls.append(overlap / len(same_true))
    p = sum(precisions) / len(precisions)
    r = sum(recalls) / len(recalls)
    f1 = 0.0 if (p + r) == 0 else 2 * p * r / (p + r)
    return p, r, f1


async def _enrich_all(
    rows: list[dict[str, object]],
) -> list[tuple[dict[str, object], RawItem, EnrichedItem]]:
    enrichment_settings = get_enrichment_settings()
    enricher = RealEnricher(
        embedder=build_embedder(),
        geocoder=GazetteerGeocoder(),
        toxicity_classifier=get_toxicity_classifier(),
    )
    print(
        f"enriching {len(rows)} items (EMBEDDER={enrichment_settings.embedder}, "
        f"TOXICITY_CLASSIFIER={enrichment_settings.toxicity_classifier}) ..."
    )
    out = []
    t0 = time.time()
    for i, row in enumerate(rows):
        raw_item = RawItem(
            id=uuid4(),
            source_id=uuid4(),
            external_id=str(row["external_id"]),
            url=str(row.get("url")) if row.get("url") else None,
            text=str(row["text"]),
            language=row["language"],  # type: ignore[arg-type]
            published_at=datetime.fromisoformat(str(row["published_at"])),
            collected_at=datetime.fromisoformat(str(row["published_at"])),
            content_hash=f"eval-stories-{row['external_id']}",
        )
        enriched = await enricher.enrich(raw_item)
        out.append((row, raw_item, enriched))
        if (i + 1) % 50 == 0:
            print(f"  ... {i + 1}/{len(rows)} ({time.time() - t0:.1f}s elapsed)")
    print(f"enrichment done in {time.time() - t0:.1f}s")
    return out


def _candidate_stories(
    stories: dict[UUID, Story], embedding: list[float], now: datetime, settings: Settings
) -> list[Story]:
    active_since = now - timedelta(hours=settings.story_active_hours)
    active = [s for s in stories.values() if s.last_seen >= active_since]
    active.sort(key=lambda s: cosine_similarity(embedding, s.centroid), reverse=True)
    return active[: settings.story_candidates]


def _district_baseline_rate(
    history: list[tuple[datetime, str | None]], district: str | None, now: datetime
) -> float | None:
    if district is None:
        return None
    lookback_start = now - timedelta(days=7)
    count = sum(1 for t, d in history if d == district and lookback_start <= t <= now)
    hours = max((now - lookback_start).total_seconds() / 3600.0, 1.0)
    return count / hours


async def replay(
    enriched_rows: list[tuple[dict[str, object], RawItem, EnrichedItem]], settings: Settings
) -> dict[str, object]:
    story_detector = EmbeddingStoryDetector(settings)
    signal_detector = WindowSignalDetector(settings)

    ordered = sorted(enriched_rows, key=lambda r: r[1].published_at)

    stories: dict[UUID, Story] = {}
    story_members: dict[UUID, list[tuple[RawItem, EnrichedItem]]] = defaultdict(list)
    predicted_story_for_external_id: dict[str, UUID] = {}
    district_history: list[tuple[datetime, str | None]] = []
    first_signal_time: dict[UUID, datetime] = {}
    signals_by_story: dict[UUID, set[str]] = defaultdict(set)

    for _row, raw_item, enriched in ordered:
        now = raw_item.published_at
        candidates = _candidate_stories(stories, enriched.embedding, now, settings)
        assigned = await story_detector.assign(
            enriched, candidates, raw_item=raw_item, now=now
        )
        stories[assigned.id] = assigned
        story_members[assigned.id].append((raw_item, enriched))
        predicted_story_for_external_id[raw_item.external_id] = assigned.id

        if assigned.item_count % settings.story_title_recompute_step == 0:
            text_members = [(r.text, e.embedding) for r, e in story_members[assigned.id]]
            title, summary = recompute_title_summary(assigned.centroid, text_members, settings)
            stories[assigned.id] = assigned.model_copy(update={"title": title, "summary": summary})

        district = enriched.places[0].district if enriched.places else None
        district_history.append((now, district))

        story_item_members = story_members[assigned.id]
        items = [e for _r, e in story_item_members]
        published_at = {e.item_id: r.published_at for r, e in story_item_members}
        older_stories = [
            s
            for s in stories.values()
            if s.id != assigned.id
            and (assigned.first_seen - timedelta(days=settings.new_claim_lookback_days))
            <= s.first_seen
            < assigned.first_seen
        ]
        baseline = _district_baseline_rate(district_history, district, now)
        new_signals = await signal_detector.detect(
            assigned,
            items,
            published_at=published_at,
            now=now,
            district_baseline_rate=baseline,
            older_stories=older_stories,
        )
        for sig in new_signals:
            signals_by_story[assigned.id].add(sig.type)
            if assigned.id not in first_signal_time:
                first_signal_time[assigned.id] = now

    return {
        "stories": stories,
        "story_members": story_members,
        "predicted": predicted_story_for_external_id,
        "first_signal_time": first_signal_time,
        "signals_by_story": signals_by_story,
    }


def _dominant_story(
    external_ids: set[str], predicted: dict[str, UUID]
) -> tuple[UUID | None, float]:
    counts = Counter(predicted[eid] for eid in external_ids if eid in predicted)
    if not counts:
        return None, 0.0
    story_id, count = counts.most_common(1)[0]
    return story_id, count / len(external_ids)


def main() -> None:
    rows = load_fixture_rows()
    enriched_rows = asyncio.run(_enrich_all(rows))

    enrichment_settings = get_enrichment_settings()
    real_embedder = enrichment_settings.embedder != "fake"

    settings = get_settings()
    result = asyncio.run(replay(enriched_rows, settings))
    predicted: dict[str, UUID] = result["predicted"]  # type: ignore[assignment]
    stories: dict[UUID, Story] = result["stories"]  # type: ignore[assignment]
    first_signal_time: dict[UUID, datetime] = result["first_signal_time"]  # type: ignore[assignment]
    signals_by_story: dict[UUID, set[str]] = result["signals_by_story"]  # type: ignore[assignment]

    all_external_ids = [str(r[1].external_id) for r in enriched_rows]
    t_start = min(r[1].published_at for r in enriched_rows)
    second_24h_ids = [
        eid
        for eid, (_row, raw_item, _e) in zip(all_external_ids, enriched_rows, strict=True)
        if raw_item.published_at >= t_start + timedelta(hours=24)
    ]

    predicted_str = {eid: str(sid) for eid, sid in predicted.items()}

    lines: list[str] = []
    lines.append("# Phase E story/signal detection evaluation\n")
    lines.append(f"Generated: {datetime.now(UTC).isoformat()}\n")
    lines.append(
        "**These are synthetic-data numbers (200 invented posts), not a measure of "
        "real-world performance.** Thresholds were calibrated on the first 24h of this "
        "same file (docs/DECISIONS.md PE-001); the numbers below are the evaluation, "
        "not the calibration.\n"
    )
    lines.append(
        f"- `EMBEDDER={enrichment_settings.embedder}`, "
        f"`TOXICITY_CLASSIFIER={enrichment_settings.toxicity_classifier}`\n"
    )

    if not real_embedder:
        lines.append(
            "\n## Clustering: NEEDS OWNER RUN\n\n"
            "This run used the fake embedder (`EMBEDDER=fake`). `FakeEmbedder`'s "
            "vectors are derived from each text's hash with no semantic relationship "
            "between paraphrases of the same claim (fixtures/README.md), so B-cubed "
            "numbers from it would be meaningless (every item effectively gets its own "
            "story). Re-run with `EMBEDDER=bge-m3 make eval-stories` for real clustering "
            "numbers.\n"
        )
    else:
        p_full, r_full, f1_full = b_cubed(all_external_ids, predicted_str)
        p_2nd, r_2nd, f1_2nd = b_cubed(second_24h_ids, predicted_str)
        lines.append("\n## Clustering (B-cubed)\n")
        lines.append(
            f"- Full 48h ({len(all_external_ids)} items): "
            f"P={p_full:.3f} R={r_full:.3f} F1={f1_full:.3f}\n"
        )
        lines.append(
            f"- Held-out second 24h ({len(second_24h_ids)} items): "
            f"P={p_2nd:.3f} R={r_2nd:.3f} F1={f1_2nd:.3f}\n"
        )

    rumour_story_id, rumour_share = _dominant_story(RUMOUR_EXTERNAL_IDS, predicted)
    tension_story_id, tension_share = _dominant_story(TENSION_EXTERNAL_IDS, predicted)

    lines.append("\n## Planted stories\n")

    def _story_section(name: str, story_id: UUID | None, share: float) -> None:
        lines.append(f"\n### {name} story\n")
        lines.append(f"- Share of items in its single largest model story: {share:.1%}\n")
        if story_id is None or story_id not in stories:
            lines.append("- No dominant model story found.\n")
            return
        sid = story_id
        types = sorted(signals_by_story.get(sid, set()))
        lines.append(f"- Signals fired: {types if types else 'none'}\n")
        if sid in first_signal_time:
            first_item_time = stories[sid].first_seen
            delta_minutes = (first_signal_time[sid] - first_item_time).total_seconds() / 60.0
            lines.append(f"- Time-to-first-signal: {delta_minutes:.1f} minutes (event time)\n")
        else:
            lines.append("- Time-to-first-signal: no signal fired\n")

    _story_section("Rumour", rumour_story_id, rumour_share)
    _story_section("Tension", tension_story_id, tension_share)

    background_story_ids = {
        sid
        for sid in stories
        if sid != rumour_story_id
        and sid != tension_story_id
        and not any(
            predicted.get(eid) == sid for eid in RUMOUR_EXTERNAL_IDS | TENSION_EXTERNAL_IDS
        )
    }
    background_with_signal = [
        sid for sid in background_story_ids if signals_by_story.get(sid)
    ]
    lines.append("\n## False signals\n")
    lines.append(
        f"- Background (non-planted) model stories with any signal: "
        f"{len(background_with_signal)} of {len(background_story_ids)}\n"
    )
    if background_with_signal:
        for sid in background_with_signal[:10]:
            lines.append(f"  - {sid}: {sorted(signals_by_story[sid])}\n")

    lines.append(
        "\n## Caveat\n\n"
        f"TOXICITY_CLASSIFIER={enrichment_settings.toxicity_classifier}: "
        "`provocative_language` depends on `inflammatory_score`, which blends the "
        "lexicon score with the toxicity model's output. With the fake toxicity "
        "classifier this signal is real but weaker/less calibrated than it would be "
        "with the real model; re-run with `TOXICITY_CLASSIFIER=real` for a fully "
        "real-model signal evaluation.\n"
    )

    REPORT_PATH.write_text("".join(lines), encoding="utf-8")
    print(f"wrote {REPORT_PATH}")
    print("".join(lines))


if __name__ == "__main__":
    main()
