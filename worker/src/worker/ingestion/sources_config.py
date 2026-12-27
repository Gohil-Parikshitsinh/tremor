"""Loads `config/sources.yaml` and upserts it into the `sources` table.

Used by `make sources-sync`. See docs/INGESTION.md for the file's format and
how to add a source.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml
from contracts.models import Language, SourceType
from sqlalchemy.ext.asyncio import AsyncSession

from worker.ingestion import store


@dataclass(frozen=True)
class SourceConfig:
    source_type: SourceType
    name: str
    url: str | None = None
    handle: str | None = None
    language_hint: Language | None = None
    # Connector-specific settings (e.g. {"subreddit": "gujarat"}, {"query": "..."},
    # {"channel": "@..."}). Merged into `sources.config` without clobbering the
    # mutable fetch state (ETag, quota counters, ...) a connector later writes there.
    settings: dict[str, Any] = field(default_factory=dict)


def _entry_url_or_handle(
    source_type: SourceType, entry: dict[str, Any]
) -> tuple[str | None, str | None]:
    if source_type == "rss":
        return entry["url"], None
    if source_type == "reddit":
        return None, entry["subreddit"]
    if source_type == "youtube":
        return None, entry.get("channel_id") or entry.get("query")
    if source_type == "telegram":
        return None, entry["channel"]
    # --- Phase A2 ---
    if source_type == "gdelt":
        # No natural "handle" for a GDELT query; the language it targets is
        # the closest thing, surfaced for admin visibility (`sources.handle`).
        return None, entry.get("gdelt_language")
    if source_type == "bluesky":
        return None, entry.get("actor") or entry.get("search_query")
    # --- end Phase A2 ---
    raise ValueError(f"unknown source type: {source_type!r}")


def _entry_settings(source_type: SourceType, entry: dict[str, Any]) -> dict[str, Any]:
    known_top_level = {
        "name", "url", "subreddit", "channel_id", "query", "channel", "language_hint"
    }
    extra = {k: v for k, v in entry.items() if k not in known_top_level}
    if source_type == "reddit":
        extra["subreddit"] = entry["subreddit"]
    elif source_type == "youtube":
        if "channel_id" in entry:
            extra["channel_id"] = entry["channel_id"]
        if "query" in entry:
            extra["query"] = entry["query"]
    elif source_type == "telegram":
        extra["channel"] = entry["channel"]
    # --- Phase A2 --- `gdelt`'s query string is re-included here because
    # "query" is already in `known_top_level` above (shared with YouTube's
    # search-query entries) and so excluded from the generic `extra` capture
    # by default; every other new field (`gdelt_language`, `actor`,
    # `search_query`, `role`, `platform`, `clean_google_news_titles`) is *not*
    # in `known_top_level`, so it already flows into `config` generically —
    # no special-casing needed for those.
    elif source_type == "gdelt":
        extra["query"] = entry["query"]
    # --- end Phase A2 ---
    return extra


def load_sources_yaml(path: str | Path) -> list[SourceConfig]:
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    configs: list[SourceConfig] = []
    for source_type in (
        "rss", "reddit", "youtube", "telegram", "gdelt", "bluesky"  # --- Phase A2 ---
    ):
        for entry in raw.get(source_type) or []:
            url, handle = _entry_url_or_handle(source_type, entry)
            configs.append(
                SourceConfig(
                    source_type=source_type,
                    name=entry["name"],
                    url=url,
                    handle=handle,
                    language_hint=entry.get("language_hint"),
                    settings=_entry_settings(source_type, entry),
                )
            )
    return configs


async def sync_sources(session: AsyncSession, path: str | Path) -> int:
    """Upsert every `config/sources.yaml` entry into `sources`. Returns the count."""
    configs = load_sources_yaml(path)
    for config in configs:
        await store.upsert_source(
            session,
            source_type=config.source_type,
            name=config.name,
            url=config.url,
            handle=config.handle,
            language_hint=config.language_hint,
            config=config.settings,
        )
    await session.commit()
    return len(configs)
