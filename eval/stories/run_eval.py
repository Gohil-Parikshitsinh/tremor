"""Evaluates the real Phase E/E2 story/signal detection pipeline against the
synthetic fixtures (see docs/CONTRACTS.md / fixtures/README.md /
eval/stories/README.md).

Replays either fixture in **event-time** order (sorted by `published_at`, not
wall-clock arrival) through the real `enrichment.enricher.RealEnricher`
(embeddings + geocoding + inflammatory score) and the real
`detection.stories.EmbeddingStoryDetector` / `detection.signals.
WindowSignalDetector`, entirely in-process (no Celery, no writes to
`stories`/`signals` — a fresh in-memory clustering run), and scores against
the planted ground truth:

  1. Clustering: B-cubed precision/recall/F1 (full window and the held-out
     second half), and the share of each planted event's items landing in its
     single largest model story.
  2. Signals: which signal types fire on the model story that holds most of
     each planted event's items, each one's time-to-first-signal in event
     time, how many background-chatter model stories got any signal at all
     (false positives), and whether the planted spam burst (v2 only) fired
     anything (it must not).

**Two datasets, two different jobs** (`eval/stories/README.md`):

- `--dataset v1` (default; `fixtures/synthetic_items.jsonl`, 200 posts/48h):
  the **tuning** set. `detection.config.Settings`' defaults were calibrated
  by hand against only its first 24h (docs/DECISIONS.md PE-001); Phase E2's
  grouping/signal experiments (`eval/stories/experiments.md`) are also
  measured here. This script does not tune anything itself; it only
  measures.
- `--dataset v2` (`fixtures/synthetic_eval_v2.jsonl`, 574 posts/72h): the
  **held-out test** set, frozen before any Phase E2 tuning (PE2-001) and
  never used to pick a threshold.

Usage: `make eval-stories` or `DATASET=v2 make eval-stories` (uses
`EMBEDDER`/`TOXICITY_CLASSIFIER`/`DATASET` from the environment, or pass
`--dataset`/`--embedder`/`--toxicity` directly). Clustering numbers are only
meaningful with `EMBEDDER=bge-m3` (the real model); with the fake embedder
every item gets its own story (see fixtures/README.md) and this script says
so instead of reporting B-cubed numbers as if they meant something.

Requires a running Postgres with the gazetteer seeded (`make seed`): real
geocoding reads the `gazetteer` table.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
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
REPORT_PATH = Path(__file__).resolve().parent / "report.md"

# --- v1 ground truth: external_id ranges (fixtures/README.md) ---
V1_PATH = REPO_ROOT / "fixtures" / "synthetic_items.jsonl"
V1_RUMOUR_IDS = {f"syn-{n:04d}" for n in range(1, 48)}
V1_TENSION_IDS = {f"syn-{n:04d}" for n in range(48, 65)}

# --- v2 ground truth: an `event_id` column, written by the generator ---
V2_PATH = REPO_ROOT / "fixtures" / "synthetic_eval_v2.jsonl"
V2_SPAM_EVENT_ID = "spam_burst_claim"


class Row:
    """One fixture post plus its ground-truth cluster id and whether it's a
    'planted' (named, graded) event, background chatter, or the spam burst."""

    __slots__ = ("data", "true_cluster", "is_background", "is_spam")

    def __init__(
        self,
        data: dict[str, object],
        true_cluster: str,
        is_background: bool,
        is_spam: bool,
    ) -> None:
        self.data = data
        self.true_cluster = true_cluster
        self.is_background = is_background
        self.is_spam = is_spam


def _v1_true_cluster(external_id: str) -> tuple[str, bool, bool]:
    if external_id in V1_RUMOUR_IDS:
        return "rumour", False, False
    if external_id in V1_TENSION_IDS:
        return "tension", False, False
    return f"bg:{external_id}", True, False


def load_rows(dataset: str) -> list[Row]:
    path = V1_PATH if dataset == "v1" else V2_PATH
    rows: list[Row] = []
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            data = json.loads(line)
            if dataset == "v1":
                true_cluster, is_background, is_spam = _v1_true_cluster(str(data["external_id"]))
            else:
                event_id = str(data["event_id"])
                is_spam = event_id == V2_SPAM_EVENT_ID
                is_background = event_id.startswith("bg_")
                true_cluster = event_id
            rows.append(Row(data, true_cluster, is_background, is_spam))
    return rows


def b_cubed(rows: list[Row], predicted: dict[str, str]) -> tuple[float, float, float]:
    """Standard B-cubed precision/recall/F1 over the given row subset.

    `predicted` maps each row's `external_id` to its predicted story id.
    """
    external_ids = [str(r.data["external_id"]) for r in rows]
    truth = {str(r.data["external_id"]): r.true_cluster for r in rows}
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
    rows: list[Row],
) -> list[tuple[Row, RawItem, EnrichedItem]]:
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
        data = row.data
        raw_item = RawItem(
            id=uuid4(),
            source_id=uuid4(),
            external_id=str(data["external_id"]),
            url=str(data.get("url")) if data.get("url") else None,
            author_handle_hash=_handle_hash(str(data.get("author_handle") or "anon")),
            text=str(data["text"]),
            language=data["language"],  # type: ignore[arg-type]
            published_at=datetime.fromisoformat(str(data["published_at"])),
            collected_at=datetime.fromisoformat(str(data["published_at"])),
            content_hash=f"eval-stories-{data['external_id']}",
        )
        enriched = await enricher.enrich(raw_item)
        out.append((row, raw_item, enriched))
        if (i + 1) % 50 == 0:
            print(f"  ... {i + 1}/{len(rows)} ({time.time() - t0:.1f}s elapsed)")
    print(f"enrichment done in {time.time() - t0:.1f}s")
    return out


def _handle_hash(handle: str) -> str:
    import hashlib

    return hashlib.sha256(f"tremor-eval-salt::{handle}".encode()).hexdigest()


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
    enriched_rows: list[tuple[Row, RawItem, EnrichedItem]], settings: Settings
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
    author_key_by_item: dict[UUID, str] = {}

    for _row, raw_item, enriched in ordered:
        author_key_by_item[enriched.item_id] = (
            raw_item.author_handle_hash or f"source:{raw_item.source_id}"
        )

    for _row, raw_item, enriched in ordered:
        now = raw_item.published_at
        candidates = _candidate_stories(stories, enriched.embedding, now, settings)
        candidate_members = {
            c.id: [(r.text, e.embedding) for r, e in story_members[c.id]] for c in candidates
        }
        assigned = await story_detector.assign(
            enriched,
            candidates,
            raw_item=raw_item,
            now=now,
            candidate_members=candidate_members,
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
            author_keys=author_key_by_item,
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


def _planted_groups(rows: list[Row]) -> dict[str, set[str]]:
    """Every non-background, non-spam true_cluster -> its member external_ids,
    in first-seen order (so v1's two names and v2's five planted event_ids
    are both reported the same way)."""
    groups: dict[str, set[str]] = defaultdict(set)
    first_seen: dict[str, datetime] = {}
    for row in rows:
        if row.is_background or row.is_spam:
            continue
        eid = str(row.data["external_id"])
        groups[row.true_cluster].add(eid)
        published_at = datetime.fromisoformat(str(row.data["published_at"]))
        if row.true_cluster not in first_seen or published_at < first_seen[row.true_cluster]:
            first_seen[row.true_cluster] = published_at
    return dict(sorted(groups.items(), key=lambda kv: first_seen[kv[0]]))


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dataset",
        choices=["v1", "v2"],
        default=os.environ.get("DATASET", "v1"),
        help="v1 = tuning fixture (default), v2 = frozen held-out test fixture",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    dataset = args.dataset
    rows = load_rows(dataset)
    enriched_rows = asyncio.run(_enrich_all(rows))

    enrichment_settings = get_enrichment_settings()
    real_embedder = enrichment_settings.embedder != "fake"

    settings = get_settings()
    result = asyncio.run(replay(enriched_rows, settings))
    predicted: dict[str, UUID] = result["predicted"]  # type: ignore[assignment]
    stories: dict[UUID, Story] = result["stories"]  # type: ignore[assignment]
    first_signal_time: dict[UUID, datetime] = result["first_signal_time"]  # type: ignore[assignment]
    signals_by_story: dict[UUID, set[str]] = result["signals_by_story"]  # type: ignore[assignment]

    t_start = min(datetime.fromisoformat(str(r.data["published_at"])) for r in rows)
    window_hours = 48.0 if dataset == "v1" else 72.0
    half = window_hours / 2.0
    held_out_rows = [
        r
        for r in rows
        if datetime.fromisoformat(str(r.data["published_at"])) >= t_start + timedelta(hours=half)
    ]

    predicted_str = {eid: str(sid) for eid, sid in predicted.items()}

    lines: list[str] = []
    lines.append(f"# Phase E2 story/signal detection evaluation — dataset {dataset}\n")
    lines.append(f"Generated: {datetime.now(UTC).isoformat()}\n")
    lines.append(
        "**These are synthetic-data numbers, not a measure of real-world performance.** "
        + (
            "v1 thresholds were calibrated on the first 24h of this same file "
            "(docs/DECISIONS.md PE-001); the numbers below are the evaluation, not "
            "the calibration.\n"
            if dataset == "v1"
            else "v2 is frozen, held-out data (docs/DECISIONS.md PE2-001) never used "
            "to pick a threshold.\n"
        )
    )
    lines.append(
        f"- `EMBEDDER={enrichment_settings.embedder}`, "
        f"`TOXICITY_CLASSIFIER={enrichment_settings.toxicity_classifier}`, "
        f"`DATASET={dataset}` ({len(rows)} items)\n"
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
        all_external_ids = [str(r.data["external_id"]) for r in rows]
        p_full, r_full, f1_full = b_cubed(rows, predicted_str)
        p_2nd, r_2nd, f1_2nd = b_cubed(held_out_rows, predicted_str)
        lines.append("\n## Clustering (B-cubed)\n")
        lines.append(
            f"- Full window ({len(all_external_ids)} items): "
            f"P={p_full:.3f} R={r_full:.3f} F1={f1_full:.3f}\n"
        )
        lines.append(
            f"- Held-out second half ({len(held_out_rows)} items): "
            f"P={p_2nd:.3f} R={r_2nd:.3f} F1={f1_2nd:.3f}\n"
        )

    lines.append("\n## Planted events\n")

    def _event_section(name: str, external_ids: set[str]) -> tuple[UUID | None, bool]:
        story_id, share = _dominant_story(external_ids, predicted)
        lines.append(f"\n### {name}\n")
        lines.append(f"- Share of items in its single largest model story: {share:.1%}\n")
        if story_id is None or story_id not in stories:
            lines.append("- No dominant model story found.\n")
            return None, False
        sid = story_id
        types = sorted(signals_by_story.get(sid, set()))
        lines.append(f"- Signals fired: {types if types else 'none'}\n")
        fired = bool(types)
        if sid in first_signal_time:
            first_item_time = stories[sid].first_seen
            delta_minutes = (first_signal_time[sid] - first_item_time).total_seconds() / 60.0
            lines.append(f"- Time-to-first-signal: {delta_minutes:.1f} minutes (event time)\n")
        else:
            lines.append("- Time-to-first-signal: no signal fired\n")
        return sid, fired

    planted = _planted_groups(rows)
    # Every model story touched by *any* planted item, not just each group's
    # single dominant story — a small fragment of the rumour story is still
    # part of the rumour, not a true background false positive.
    planted_touched_story_ids: set[UUID] = {
        predicted[eid]
        for eids in planted.values()
        for eid in eids
        if eid in predicted
    }
    planted_detected = 0
    for name, external_ids in planted.items():
        _sid, fired = _event_section(name, external_ids)
        _story_id, share = _dominant_story(external_ids, predicted)
        if share >= 0.70 and fired:
            planted_detected += 1
    lines.append(
        f"\n- **{planted_detected} of {len(planted)} planted events detected** "
        "(largest-story share \u2265 70% and at least one signal)\n"
    )

    spam_rows = [r for r in rows if r.is_spam]
    if spam_rows:
        spam_ids = {str(r.data["external_id"]) for r in spam_rows}
        sid, share = _dominant_story(spam_ids, predicted)
        lines.append("\n## Spam burst\n")
        lines.append(
            f"- Share of spam-burst items in its single largest model story: {share:.1%}\n"
        )
        spam_signals = sorted(signals_by_story.get(sid, set())) if sid else []
        lines.append(f"- Signals fired on that story: {spam_signals if spam_signals else 'none'}\n")
        verdict = "YES (target missed)" if spam_signals else "no (target met)"
        lines.append(f"- Spam burst fired a signal: {verdict}\n")

    spam_touched_story_ids = {
        predicted[str(r.data["external_id"])]
        for r in spam_rows
        if str(r.data["external_id"]) in predicted
    }
    background_story_ids = {
        sid
        for sid in stories
        if sid not in planted_touched_story_ids and sid not in spam_touched_story_ids
    }
    background_with_signal = [sid for sid in background_story_ids if signals_by_story.get(sid)]
    lines.append("\n## False signals\n")
    rate = (
        len(background_with_signal) / len(background_story_ids) if background_story_ids else 0.0
    )
    lines.append(
        f"- Background (non-planted, non-spam) model stories with any signal: "
        f"{len(background_with_signal)} of {len(background_story_ids)} ({rate:.1%})\n"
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

    out_path = REPORT_PATH if dataset == "v1" else REPORT_PATH.with_name(f"report_{dataset}.md")
    out_path.write_text("".join(lines), encoding="utf-8")
    print(f"wrote {out_path}")
    print("".join(lines))


if __name__ == "__main__":
    main()
