"""Phase E's real `SignalDetector`: explainable, event-time windowed signals.

`WindowSignalDetector.detect` structurally satisfies
`contracts.interfaces.SignalDetector.detect(story, items) -> list[Signal]`.
Real callers (`worker.tasks.detect_signals`) additionally pass `published_at`
(a `{item_id: datetime}` map — `EnrichedItem` carries no timestamp), `now`
(the event time to evaluate "latest window" as of — never `datetime.now()`),
and the optional `district_baseline_rate`/`older_stories` context each signal
type needs; see docs/DECISIONS.md PE-002 for why these are keyword-only
extensions rather than new required Protocol parameters.

Every signal deliberately only ever looks at: embeddings (via cosine
similarity), places/districts, timestamps, and the `inflammatory_score`/
`toxicity_score` numbers `enrichment.scoring` already computed. None of this
module reads `EnrichedItem.entities` or item text, so no rule can become more
or less likely to fire because of which community, religion, caste or party
is mentioned — see `detection/tests/test_ethics.py`.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from uuid import UUID, uuid4

import numpy as np
from contracts.models import EnrichedItem, Signal, Story

from detection._math import cosine_similarity
from detection.config import Settings, get_settings


class WindowSignalDetector:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    async def detect(
        self,
        story: Story,
        items: list[EnrichedItem],
        *,
        published_at: dict[UUID, datetime] | None = None,
        now: datetime | None = None,
        district_baseline_rate: float | None = None,
        older_stories: list[Story] | None = None,
        author_keys: dict[UUID, str] | None = None,
    ) -> list[Signal]:
        if published_at is None or now is None:
            raise ValueError(
                "WindowSignalDetector.detect requires published_at= and now= "
                "(event time) in real use; only a bare Protocol-shape call "
                "may omit them, and will raise."
            )
        # Phase E2 (docs/DECISIONS.md, "Reduce false signals"): a story below
        # the minimum size gets no signal at all, whatever its per-item
        # numbers look like. Checked against the actual member list passed
        # in, not a possibly-stale Story.item_count.
        if len(items) < self.settings.signal_min_story_items:
            return []

        # Global distinct-author gate (docs/DECISIONS.md PE2-002): a story
        # whose every item traces back to one real author/source gets *no*
        # signal of any type, not just no spike/fast_spread — one voice
        # repeating itself isn't organic corroboration, however inflammatory
        # its wording. `_spike`/`_fast_spread` additionally re-check this
        # over just their own (narrower) time window, in case a story's
        # overall authorship is diverse but its latest burst isn't.
        overall_distinct_authors = self._distinct_author_count(items, author_keys)
        if (
            overall_distinct_authors is not None
            and overall_distinct_authors < self.settings.signal_min_distinct_authors
        ):
            return []

        item_ids = {i.item_id for i in items}
        times = {iid: t for iid, t in published_at.items() if iid in item_ids}

        signals: list[Signal] = []

        spike = self._spike(story, items, times, now, district_baseline_rate, author_keys)
        if spike is not None:
            signals.append(spike)

        spread = self._fast_spread(story, items, times, author_keys)
        if spread is not None:
            signals.append(spread)

        provocative = self._provocative_language(story, items, times, now)
        if provocative is not None:
            signals.append(provocative)

        new_claim = self._new_claim(story, items, now, older_stories or [])
        if new_claim is not None:
            signals.append(new_claim)

        return signals

    def _distinct_author_count(
        self, items: list[EnrichedItem], author_keys: dict[UUID, str] | None
    ) -> int | None:
        """None means "unknown" (caller didn't supply author_keys): the
        distinct-author gate is skipped entirely in that case, not treated
        as zero/failing — see docs/DECISIONS.md PE2-002."""
        if author_keys is None:
            return None
        keys = {author_keys[i.item_id] for i in items if i.item_id in author_keys}
        return len(keys)

    # --- spike ---
    def _spike(
        self,
        story: Story,
        items: list[EnrichedItem],
        times: dict[UUID, datetime],
        now: datetime,
        district_baseline_rate: float | None,
        author_keys: dict[UUID, str] | None = None,
    ) -> Signal | None:
        s = self.settings
        window_start = now - timedelta(minutes=s.signal_window_minutes)
        window_items = [i for i in items if times.get(i.item_id, now) > window_start]
        window_count = len(window_items)
        if window_count < s.signal_spike_min_count:
            return None

        distinct_authors = self._distinct_author_count(window_items, author_keys)
        if distinct_authors is not None and distinct_authors < s.signal_min_distinct_authors:
            return None

        earlier_items = [i for i in items if times.get(i.item_id, now) <= window_start]
        story_age_hours = max((window_start - story.first_seen).total_seconds() / 3600.0, 0.0)
        if earlier_items and story_age_hours > 0:
            baseline_rate = len(earlier_items) / story_age_hours  # items/hour
        elif district_baseline_rate is not None:
            baseline_rate = district_baseline_rate
        else:
            baseline_rate = 0.0

        window_hours = s.signal_window_minutes / 60.0
        window_rate = window_count / window_hours
        if baseline_rate <= 0.0:
            ratio = float("inf") if window_count >= s.signal_spike_min_count else 0.0
        else:
            ratio = window_rate / baseline_rate

        if ratio < s.signal_spike_ratio:
            return None

        score = 1.0 if ratio == float("inf") else min(1.0, ratio / (s.signal_spike_ratio * 3))
        return Signal(
            id=uuid4(),
            story_id=story.id,
            type="spike",
            score=round(score, 4),
            window_start=window_start,
            window_end=now,
            details={
                "window_count": window_count,
                "window_rate_per_hour": round(window_rate, 3),
                "baseline_rate_per_hour": round(baseline_rate, 3) if baseline_rate not in (
                    float("inf"),
                ) else None,
                "ratio": None if ratio == float("inf") else round(ratio, 3),
                "used_district_baseline": not earlier_items and district_baseline_rate is not None,
                "distinct_authors": distinct_authors,
                "min_distinct_authors_required": s.signal_min_distinct_authors,
            },
        )

    # --- fast_spread ---
    def _fast_spread(
        self,
        story: Story,
        items: list[EnrichedItem],
        times: dict[UUID, datetime],
        author_keys: dict[UUID, str] | None = None,
    ) -> Signal | None:
        s = self.settings
        window_end = story.first_seen + timedelta(hours=s.spread_window_hours)
        first_seen_by_district: dict[str, datetime] = {}
        in_window_items: list[EnrichedItem] = []
        for item in items:
            t = times.get(item.item_id)
            if t is None or t > window_end:
                continue
            in_window_items.append(item)
            for place in item.places:
                if place.district is None:
                    continue
                existing = first_seen_by_district.get(place.district)
                if existing is None or t < existing:
                    first_seen_by_district[place.district] = t

        distinct_districts = len(first_seen_by_district)
        if distinct_districts < s.spread_min_districts:
            return None

        distinct_authors = self._distinct_author_count(in_window_items, author_keys)
        if distinct_authors is not None and distinct_authors < s.signal_min_distinct_authors:
            return None

        ordered_districts = sorted(first_seen_by_district.items(), key=lambda kv: kv[1])
        last_arrival = ordered_districts[-1][1]
        elapsed_hours = max((last_arrival - story.first_seen).total_seconds() / 3600.0, 1e-6)
        growth_rate = distinct_districts / elapsed_hours

        score = min(1.0, distinct_districts / (s.spread_min_districts * 2))
        return Signal(
            id=uuid4(),
            story_id=story.id,
            type="fast_spread",
            score=round(score, 4),
            window_start=story.first_seen,
            window_end=min(last_arrival, window_end),
            details={
                "distinct_districts": distinct_districts,
                "districts_in_order": [d for d, _ in ordered_districts],
                "elapsed_hours": round(elapsed_hours, 3),
                "growth_rate_districts_per_hour": round(growth_rate, 3),
                "distinct_authors": distinct_authors,
                "min_distinct_authors_required": s.signal_min_distinct_authors,
            },
        )

    # --- provocative_language ---
    def _provocative_language(
        self,
        story: Story,
        items: list[EnrichedItem],
        times: dict[UUID, datetime],
        now: datetime,
    ) -> Signal | None:
        s = self.settings
        window_start = now - timedelta(minutes=s.signal_window_minutes)
        recent = [i for i in items if times.get(i.item_id, now) > window_start]
        pool = recent if len(recent) >= s.provocative_min_items else items
        if len(pool) < s.provocative_min_items:
            return None

        scores = np.array([i.inflammatory_score for i in pool], dtype=np.float64)
        quartile_value = float(np.quantile(scores, s.provocative_quartile))
        if quartile_value < s.provocative_score_floor:
            return None

        return Signal(
            id=uuid4(),
            story_id=story.id,
            type="provocative_language",
            score=round(min(1.0, quartile_value), 4),
            window_start=window_start if pool is recent else story.first_seen,
            window_end=now,
            details={
                "item_count": len(pool),
                "quartile": s.provocative_quartile,
                "quartile_value": round(quartile_value, 4),
                "floor": s.provocative_score_floor,
            },
        )

    # --- new_claim ---
    def _new_claim(
        self,
        story: Story,
        items: list[EnrichedItem],
        now: datetime,
        older_stories: list[Story],
    ) -> Signal | None:
        s = self.settings
        age_hours = (now - story.first_seen).total_seconds() / 3600.0
        if age_hours > s.new_claim_hours:
            return None
        if story.item_count < s.new_claim_min_items:
            return None

        lookback_start = story.first_seen - timedelta(days=s.new_claim_lookback_days)
        candidates = [
            older
            for older in older_stories
            if older.id != story.id and lookback_start <= older.first_seen < story.first_seen
        ]

        nearest_id: UUID | None = None
        nearest_similarity = -1.0
        for older in candidates:
            sim = cosine_similarity(story.centroid, older.centroid)
            if sim > nearest_similarity:
                nearest_similarity = sim
                nearest_id = older.id

        if nearest_similarity >= s.new_claim_similarity_ceiling:
            return None

        effective_similarity = max(nearest_similarity, 0.0)
        score = round(1.0 - effective_similarity, 4)
        return Signal(
            id=uuid4(),
            story_id=story.id,
            type="new_claim",
            score=score,
            window_start=story.first_seen,
            window_end=now,
            details={
                "nearest_older_story_id": str(nearest_id) if nearest_id else None,
                "nearest_similarity": None if nearest_id is None else round(nearest_similarity, 4),
                "similarity_ceiling": s.new_claim_similarity_ceiling,
                "age_hours": round(age_hours, 3),
            },
        )
