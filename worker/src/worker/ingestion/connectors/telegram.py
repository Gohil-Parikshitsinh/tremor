"""`TelegramConnector`: public channels only, via Telethon.

Satisfies `contracts.interfaces.Connector`. Uses the owner's `api_id`/`api_hash`
and a pre-generated session string (see docs/INGESTION.md for how to create
one out-of-band; never interactive inside a worker process). Optional: if
`TELEGRAM_API_ID`/`TELEGRAM_API_HASH`/`TELEGRAM_SESSION_STRING` are absent, the
connector disables itself with one clear log line and nothing else breaks.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from uuid import UUID

from contracts.models import RawItem

from worker.ingestion.build import build_raw_item

logger = logging.getLogger(__name__)


class TelegramConnector:
    """Fetches recent messages from one public Telegram channel."""

    def __init__(
        self,
        *,
        source_id: UUID,
        channel: str,
        salt: str,
        api_id: str | None,
        api_hash: str | None,
        session_string: str | None,
        message_limit: int = 200,
    ) -> None:
        self._source_id = source_id
        self._channel = channel
        self._salt = salt
        self._api_id = api_id
        self._api_hash = api_hash
        self._session_string = session_string
        self._message_limit = message_limit

    @property
    def enabled(self) -> bool:
        return bool(self._api_id and self._api_hash and self._session_string)

    async def fetch(self, since: datetime) -> list[RawItem]:
        if not self.enabled:
            logger.info(
                "telegram connector for %s disabled: TELEGRAM_API_ID/TELEGRAM_API_HASH/"
                "TELEGRAM_SESSION_STRING not set",
                self._channel,
            )
            return []

        # Imported lazily so Telethon (and its dependency on a real event loop /
        # MTProto connection) is only ever touched when the connector is enabled;
        # every test exercises this connector with `enabled=False` or a stubbed
        # client, never a real Telegram connection.
        from telethon import TelegramClient
        from telethon.sessions import StringSession

        items: list[RawItem] = []
        dropped = 0
        client = TelegramClient(
            StringSession(self._session_string), int(self._api_id), self._api_hash  # type: ignore[arg-type]
        )
        async with client:
            entity = await client.get_entity(self._channel)
            async for message in client.iter_messages(entity, limit=self._message_limit):
                if message.date is None:
                    continue
                published_at = message.date
                if published_at.tzinfo is None:
                    published_at = published_at.replace(tzinfo=UTC)
                if published_at < since:
                    break  # iter_messages is newest-first
                text = message.message or ""
                if not text:
                    dropped += 1
                    continue
                sender = await message.get_sender()
                # A broadcast channel's messages are authored by the channel
                # itself, not an individual; use its public @username (never a
                # first/last name) as the author-identity input to hashing, and
                # only if Telethon resolved one.
                author_handle = getattr(sender, "username", None) if sender else None
                raw_item = build_raw_item(
                    source_id=self._source_id,
                    external_id=str(message.id),
                    url=f"https://t.me/{self._channel.lstrip('@')}/{message.id}",
                    author_handle=author_handle,
                    raw_text=text,
                    published_at=published_at,
                    collected_at=datetime.now(UTC),
                    salt=self._salt,
                )
                if raw_item is None:
                    dropped += 1
                    continue
                items.append(raw_item)

        if dropped:
            logger.info(
                "telegram connector %s dropped %d messages (unsupported language or empty text)",
                self._channel,
                dropped,
            )
        return items
