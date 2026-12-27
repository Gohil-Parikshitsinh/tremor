from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+asyncpg://tremor_app:tremor_app_dev_pw@localhost:5432/tremor"
    redis_url: str = "redis://localhost:6379/0"
    app_name: str = "tremor-api"
    # 5173: dashboard dev server (`web` via `pnpm dev`/`vite preview`).
    # 5174: labelling tool's own dev server, used when `label.html` is served
    # standalone (e.g. Phase D's Playwright suite runs it on a separate port
    # from the dashboard suite so the two e2e suites stay isolated) rather
    # than from the single combined `pnpm dev` server on 5173.
    cors_allow_origins: list[str] = ["http://localhost:5173", "http://localhost:5174"]
    # Phase D: directory `eval/labelling/sample.py` writes `<name>.txt` sample
    # files into; `GET /v1/labels/next|progress|export` read from it by `sample`
    # name. Relative paths resolve against the process's cwd (repo root for
    # `make`/pytest; mounted read-only at /app/eval/labelling/samples in
    # docker-compose for the `api` service).
    label_samples_dir: str = "eval/labelling/samples"


@lru_cache
def get_settings() -> Settings:
    return Settings()
