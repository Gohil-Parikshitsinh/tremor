"""Settings for Phase E's real story/signal detection.

Deliberately its own `Settings` (not imported from `api` or `worker`), the
same pattern `enrichment.config` uses — see docs/DETECTION.md. Every
threshold the detectors use is here, as config, not hard-coded in the
clustering/signal logic, so it can be calibrated (see `eval/stories/`)
without touching the detection code.
"""

from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+asyncpg://tremor_app:tremor_app_dev_pw@localhost:5432/tremor"
    redis_url: str = "redis://localhost:6379/0"

    # --- Story detection ---
    # How far back (from the item's own published_at, i.e. event time) a
    # story can be and still be considered "active" enough to join.
    story_active_hours: float = 72.0
    # How many nearest-centroid candidates the task retrieves via the HNSW
    # index before the detector picks among them.
    story_candidates: int = 10
    # Cosine-similarity floor to join the best candidate; below it, a new
    # story starts. Calibrated on the first 24h of fixtures (real bge-m3
    # embeddings): the planted rumour story's own items average ~0.58
    # cosine similarity to each other (paraphrases across EN/HI/GU/Hinglish
    # score lower than same-language near-duplicates), while unrelated
    # first-24h items average ~0.37 (max ~0.65) similarity to a rumour item —
    # see eval/stories/report.md and docs/DECISIONS.md PE-001.
    story_join_threshold: float = 0.60
    # Added to the cosine similarity (not compared against it directly) when
    # the item and the candidate story share a district, so a same-place
    # near-duplicate joins slightly more readily than an identical-score
    # story in an unrelated district. Documented/tested in test_stories.py.
    # Phase E2 raised this from 0.03 to 0.12 (eval/stories/experiments.md,
    # experiments 07-10): a same-district match is exactly what `fast_spread`
    # needs to see spreading across several districts, and a bigger
    # place-boost (still additive-only, never a penalty — see
    # docs/DETECTION.md) measurably improved both planted events to 100%
    # share on v1 without raising the global join threshold (which costs the
    # cross-language rumour's recall, per PE-001).
    story_district_boost: float = 0.12
    # Two active stories whose centroids' cosine similarity exceeds this are
    # merged by the periodic merge pass. Deliberately higher than the join
    # threshold: merging is harder to undo than joining, so it should only
    # catch near-duplicates the join step itself failed to catch (e.g. two
    # concurrently-created stories for the same event).
    story_merge_threshold: float = 0.92
    # --- Phase E2 ---
    # Merging never produces a story whose combined members' mean pairwise
    # cosine similarity would fall below this floor (detection.stories.
    # merge_keeps_cohesion), even if the two centroids themselves cleared
    # story_merge_threshold. See docs/DECISIONS.md PE2-004.
    story_merge_min_cohesion: float = 0.35
    # Short texts (e.g. GDELT/Google-News headlines) join more readily: a
    # terse headline's embedding is noisier/less discriminative than a full
    # post's, so a lower floor avoids spuriously splitting the same short
    # headline, reworded, into separate stories. Text at/under this length
    # (raw_item.text) uses story_join_threshold_short_text instead of
    # story_join_threshold. See eval/stories/experiments.md.
    story_short_text_max_chars: int = 80
    story_join_threshold_short_text: float = 0.55
    # Time decay: a candidate story's effective similarity is discounted the
    # longer it's been since the story was last active (relative to the new
    # item's own published_at, i.e. event time), halving every
    # story_time_decay_half_life_hours. A story that's gone quiet for a long
    # time has to match more closely to keep absorbing new items, reducing
    # drift/over-merging in long-lived stories without penalizing a story
    # that's still actively posting. Set to 0 to disable (no decay).
    # 24h measured best on v1 (eval/stories/experiments.md, experiments 02,
    # 06-10): improves held-out precision (0.129 -> 0.157-0.171) and lowers
    # the background false-signal rate without costing recall.
    story_time_decay_half_life_hours: float = 24.0
    # Anti-chaining: an item must be similar enough to the candidate story's
    # centroid (as today) *and* to at least one of its most-central existing
    # members, not just the (potentially drifted) centroid. Disabled when the
    # caller doesn't supply candidate_members (see docs/DECISIONS.md PE2-003).
    story_anti_chain_members_checked: int = 5
    story_anti_chain_min_member_similarity: float = 0.45
    # --- end Phase E2 ---
    # Recompute title/summary every Nth member added (not on every item).
    story_title_recompute_step: int = 5
    story_title_max_chars: int = 120
    story_summary_max_sentences: int = 3

    # --- Signal detection ---
    signal_window_minutes: int = 60
    signal_spike_min_count: int = 3
    # ratio of window rate to baseline rate that counts as a spike.
    signal_spike_ratio: float = 2.0
    spread_window_hours: float = 6.0
    spread_min_districts: int = 3
    provocative_quartile: float = 0.75
    provocative_min_items: int = 5
    provocative_score_floor: float = 0.5
    new_claim_min_items: int = 3
    new_claim_hours: float = 6.0
    new_claim_lookback_days: float = 14.0
    new_claim_similarity_ceiling: float = 0.6
    # --- Phase E2 ---
    # No signal at all for a story with fewer than this many items — a
    # 1-2 item story is too small to say anything about, however sharp its
    # per-item numbers look. Checked against the actual item list passed to
    # WindowSignalDetector.detect (the story's current member count), not a
    # possibly-stale Story.item_count field.
    signal_min_story_items: int = 3
    # spike/fast_spread need at least this many *distinct* authors (by
    # author_handle_hash, or by source_id when an item has no author hash —
    # see docs/DECISIONS.md PE2-002) among the items that would otherwise
    # make the signal fire, so one account (or one outlet) alone cannot fake
    # a spike/spread. Disabled when the caller doesn't supply author_keys.
    signal_min_distinct_authors: int = 2
    # --- end Phase E2 ---

    # --- Tasks / queueing ---
    story_on_enrich: bool = True
    signal_debounce_seconds: int = 120
    verify_on_signal: bool = False
    verify_threshold: float = 0.6
    verify_resend_delta: float = 0.15


@lru_cache
def get_settings() -> Settings:
    return Settings()
