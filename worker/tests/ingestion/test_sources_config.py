from __future__ import annotations

from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession
from worker.ingestion import store
from worker.ingestion.sources_config import load_sources_yaml, sync_sources

SAMPLE_YAML = """
rss:
  - name: "Phase A test: sample rss"
    url: "https://example.test/feed.xml"
    language_hint: en
reddit:
  - name: "Phase A test: sample subreddit"
    subreddit: "example"
youtube:
  - name: "Phase A test: sample channel"
    channel_id: "UC_example"
  - name: "Phase A test: sample query"
    query: "example gujarat news"
telegram:
  - name: "Phase A test: sample channel telegram"
    channel: "@example_public_channel"
"""


def test_load_sources_yaml_parses_every_type(tmp_path: Path) -> None:
    path = tmp_path / "sources.yaml"
    path.write_text(SAMPLE_YAML, encoding="utf-8")

    configs = load_sources_yaml(path)
    by_name = {c.name: c for c in configs}

    rss = by_name["Phase A test: sample rss"]
    assert rss.source_type == "rss"
    assert rss.url == "https://example.test/feed.xml"
    assert rss.language_hint == "en"

    reddit = by_name["Phase A test: sample subreddit"]
    assert reddit.source_type == "reddit"
    assert reddit.handle == "example"
    assert reddit.settings["subreddit"] == "example"

    youtube_channel = by_name["Phase A test: sample channel"]
    assert youtube_channel.source_type == "youtube"
    assert youtube_channel.settings["channel_id"] == "UC_example"

    youtube_query = by_name["Phase A test: sample query"]
    assert youtube_query.settings["query"] == "example gujarat news"

    telegram = by_name["Phase A test: sample channel telegram"]
    assert telegram.source_type == "telegram"
    assert telegram.handle == "@example_public_channel"


async def test_sync_sources_upserts_every_entry(
    tmp_path: Path, db_session: AsyncSession
) -> None:
    path = tmp_path / "sources.yaml"
    path.write_text(SAMPLE_YAML, encoding="utf-8")

    count = await sync_sources(db_session, path)
    assert count == 5

    source_id = store.source_id_for("rss", "Phase A test: sample rss")
    row = await store.get_source(db_session, source_id)
    assert row is not None
    assert row.url == "https://example.test/feed.xml"
    assert row.language_hint == "en"

    # Re-running is a no-op in row count (idempotent upsert).
    count_again = await sync_sources(db_session, path)
    assert count_again == 5
