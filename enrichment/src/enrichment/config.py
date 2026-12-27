"""Settings for the enrichment package: model choice, thresholds, DB connection.

Deliberately its own `Settings` (not imported from `api` or `worker`) so this
package has no dependency on either app — see docs/ENRICHMENT.md.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

EmbedderKind = Literal["fake", "bge-m3"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+asyncpg://tremor_app:tremor_app_dev_pw@localhost:5432/tremor"

    # Tests and CI must always use the fake embedder (contracts.fakes.FakeEmbedder);
    # only a worker process serving real traffic should set EMBEDDER=bge-m3.
    embedder: EmbedderKind = "fake"
    embedder_model_name: str = "BAAI/bge-m3"
    embedder_batch_size: int = 16

    toxicity_model_name: str = "textdetox/xlmr-large-toxicity-classifier"
    # Set to "fake" in tests/CI to skip loading the real toxicity model.
    toxicity_classifier: Literal["fake", "real"] = "fake"

    # Gazetteer trigram-match tuning.
    geocoder_trigram_threshold: float = 0.45
    geocoder_min_token_length: int = 3

    lexicon_version: str = "pb-lexicon-v1"


@lru_cache
def get_settings() -> Settings:
    return Settings()
