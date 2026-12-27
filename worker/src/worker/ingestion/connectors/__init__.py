from __future__ import annotations

from worker.ingestion.connectors.fixture import FixtureConnector
from worker.ingestion.connectors.reddit import RedditConnector
from worker.ingestion.connectors.rss import RssConnector
from worker.ingestion.connectors.telegram import TelegramConnector
from worker.ingestion.connectors.youtube import YouTubeConnector

__all__ = [
    "FixtureConnector",
    "RedditConnector",
    "RssConnector",
    "TelegramConnector",
    "YouTubeConnector",
]
