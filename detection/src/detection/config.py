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
    story_district_boost: float = 0.03
    # Two active stories whose centroids' cosine similarity exceeds this are
    # merged by the periodic merge pass. Deliberately higher than the join
    # threshold: merging is harder to undo than joining, so it should only
    # catch near-duplicates the join step itself failed to catch (e.g. two
    # concurrently-created stories for the same event).
    story_merge_threshold: float = 0.92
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

    # --- Tasks / queueing ---
    story_on_enrich: bool = True
    signal_debounce_seconds: int = 120
    verify_on_signal: bool = False
    verify_threshold: float = 0.6
    verify_resend_delta: float = 0.15


@lru_cache
def get_settings() -> Settings:
    return Settings()
