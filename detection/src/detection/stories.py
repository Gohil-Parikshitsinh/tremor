"""Phase E's real `StoryDetector`: nearest-centroid clustering on event time.

`EmbeddingStoryDetector.assign` structurally satisfies
`contracts.interfaces.StoryDetector.assign(item, candidate_stories) -> Story`
exactly (see `contracts/tests` for the Protocol-conformance check this module
is held to). Real callers (`worker.tasks.assign_story`) additionally pass
`raw_item` and `now` as keyword-only arguments: `EnrichedItem` carries neither
the item's raw text nor its `published_at` (event time), and `contracts/` is
frozen, so these are optional (defaulted) extensions to the Protocol method
rather than new required positional parameters — see docs/DECISIONS.md
PE-002. `now` must always be the item's own `published_at`; this module never
calls `datetime.now()`.
"""

from __future__ import annotations

from datetime import datetime
from uuid import uuid4

from contracts.models import EnrichedItem, RawItem, Story

from detection._math import cosine_similarity, normalize, running_mean
from detection.config import Settings, get_settings
from detection.text import first_sentence, split_sentences


class EmbeddingStoryDetector:
    """Join the most similar active candidate story, or start a new one."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    async def assign(
        self,
        item: EnrichedItem,
        candidate_stories: list[Story],
        *,
        raw_item: RawItem | None = None,
        now: datetime | None = None,
    ) -> Story:
        if now is None:
            raise ValueError(
                "EmbeddingStoryDetector.assign requires now= (the item's own "
                "published_at, i.e. event time) in real use; only a bare "
                "Protocol-shape call may omit it, and will raise."
            )

        district = item.places[0].district if item.places else None

        best: Story | None = None
        best_score = float("-inf")
        for candidate in candidate_stories:
            score = cosine_similarity(item.embedding, candidate.centroid)
            if district is not None and candidate.district == district:
                score += self.settings.story_district_boost
            if score > best_score:
                best_score = score
                best = candidate

        if best is not None and best_score >= self.settings.story_join_threshold:
            return self._join(best, item, now=now)

        return self._new_story(item, raw_item=raw_item, district=district, now=now)

    def _join(self, story: Story, item: EnrichedItem, *, now: datetime) -> Story:
        n = story.item_count
        new_centroid = normalize(running_mean(story.centroid, n, item.embedding))
        new_area = _mean_area(story.area, n, item.location)
        return story.model_copy(
            update={
                "centroid": new_centroid,
                "area": new_area,
                "item_count": n + 1,
                "first_seen": min(story.first_seen, now),
                "last_seen": max(story.last_seen, now),
            }
        )

    def _new_story(
        self,
        item: EnrichedItem,
        *,
        raw_item: RawItem | None,
        district: str | None,
        now: datetime,
    ) -> Story:
        text = raw_item.text if raw_item is not None else ""
        if text:
            title = first_sentence(text, self.settings.story_title_max_chars)
            summary = title
        else:
            title = f"Emerging story ({item.item_id})"
            summary = "No text available yet."
        return Story(
            id=uuid4(),
            title=title,
            summary=summary,
            centroid=normalize(item.embedding),
            area=item.location,
            district=district,
            first_seen=now,
            last_seen=now,
            item_count=1,
        )


def _mean_area(
    prev_area: tuple[float, float] | None,
    prev_count: int,
    new_location: tuple[float, float] | None,
) -> tuple[float, float] | None:
    """Running mean of member locations, ignoring items with no location.

    Known limitation (documented in docs/DETECTION.md): `Story` (a frozen
    `contracts/` model) has no separate "how many members had a location"
    counter, so this approximates using `prev_count` (every member so far,
    located or not) as the running-mean weight rather than the true count of
    previously-located members. When most members are geocoded this is a
    good approximation; it skews towards (0,0)-adjacent drift only in the
    unlikely case where a story has many ungeocoded members followed by a
    late geocoded one.
    """
    if new_location is None:
        return prev_area
    if prev_area is None:
        return new_location
    prev_lon, prev_lat = prev_area
    new_lon, new_lat = new_location
    total = prev_count + 1
    return (
        (prev_lon * prev_count + new_lon) / total,
        (prev_lat * prev_count + new_lat) / total,
    )


def recompute_title_summary(
    centroid: list[float],
    members: list[tuple[str, list[float]]],
    settings: Settings | None = None,
) -> tuple[str, str]:
    """Title = most central member's first sentence; summary = up to N most
    central *distinct* sentences across all members, most-central-first.

    `members` is `(raw_text, embedding)` for every item currently in the
    story. No LLM, no translation: sentences are used verbatim, in their
    original language/script. Pure function (no DB access), so it is unit
    tested directly on constructed embeddings/texts; the Celery task
    (`worker.tasks.assign_story`) is what fetches `members` from Postgres and
    calls this only every `story_title_recompute_step`-th member (not on
    every item).
    """
    settings = settings or get_settings()
    if not members:
        return "", ""

    scored = sorted(members, key=lambda m: cosine_similarity(m[1], centroid), reverse=True)
    title = first_sentence(scored[0][0], settings.story_title_max_chars)

    seen: set[str] = set()
    summary_sentences: list[str] = []
    for text, _embedding in scored:
        for sentence in split_sentences(text):
            if sentence in seen:
                continue
            seen.add(sentence)
            summary_sentences.append(sentence)
            if len(summary_sentences) >= settings.story_summary_max_sentences:
                break
        if len(summary_sentences) >= settings.story_summary_max_sentences:
            break

    summary = " ".join(summary_sentences) if summary_sentences else title
    return title, summary
