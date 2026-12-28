"""Phase A's own settings, kept separate from `worker.config.Settings`.

`worker.config.Settings` is a shared file (database/redis URLs used by every
phase's Celery tasks); this module owns every environment variable that only
ingestion needs, so later phases editing `worker/src/worker/config.py` never
collide with Phase A's settings.

No explicit `alias=` is needed on any field below: pydantic-settings already
matches a field name to its upper-cased env var name by default (e.g.
`author_hash_salt` <-> `AUTHOR_HASH_SALT`), which also keeps this class's
constructor callable by field name in tests without needing the pydantic mypy
plugin (not configured anywhere else in this workspace).
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_SOURCES_YAML = REPO_ROOT / "config" / "sources.yaml"
DEFAULT_FIXTURE_JSONL = REPO_ROOT / "fixtures" / "synthetic_items.jsonl"


class IngestionSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Required outside tests: salts `author_handle_hash`. `get_ingestion_settings`
    # raises at startup if this is missing and `tremor_testing` is not set (see
    # `require_author_hash_salt`).
    author_hash_salt: str | None = None
    tremor_testing: bool = False

    enrich_on_ingest: bool = True
    ingest_interval_minutes: int = 10
    sources_yaml_path: str = str(DEFAULT_SOURCES_YAML)
    fixture_items_path: str = str(DEFAULT_FIXTURE_JSONL)

    # --- Reddit (OAuth script app, read-only) ---
    reddit_client_id: str | None = None
    reddit_client_secret: str | None = None
    reddit_user_agent: str = "tremor-ingestion/0.1 (by /u/tremor-bot)"

    # --- YouTube Data API v3 ---
    youtube_api_key: str | None = None
    youtube_daily_quota_limit: int = 9000

    # --- Telegram (Telethon, public channels only) ---
    telegram_api_id: str | None = None
    telegram_api_hash: str | None = None
    telegram_session_string: str | None = None

    # --- Phase A2: free sources ---
    # A descriptive User-Agent with a real contact URL, per this phase's
    # "respect each provider" rule; used by GdeltConnector (GDELT's DOC API
    # has no auth, but still deserves an identifiable client).
    ingestion_contact_url: str = "https://github.com/tremor-project/tremor"
    # GDELT asks API users for at most one request every 5s; shared across
    # worker processes via ingestion/ratelimit.RedisRateLimiter.
    gdelt_min_interval_seconds: float = 5.0
    # Bluesky app password (free account): needed only for keyword search;
    # author feeds run with no credentials at all. See docs/INGESTION.md.
    bluesky_handle: str | None = None
    bluesky_app_password: str | None = None
    # --- end Phase A2 ---

    def require_author_hash_salt(self) -> str:
        if self.author_hash_salt:
            return self.author_hash_salt
        if self.tremor_testing:
            return "tremor-test-salt-not-for-production"
        raise RuntimeError(
            "AUTHOR_HASH_SALT is required outside tests: set it in .env before running "
            "any ingestion connector or task. See docs/INGESTION.md."
        )


@lru_cache
def get_ingestion_settings() -> IngestionSettings:
    return IngestionSettings()
