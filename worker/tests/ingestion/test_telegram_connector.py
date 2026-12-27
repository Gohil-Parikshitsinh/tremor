from __future__ import annotations

import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest
from worker.ingestion.connectors.telegram import TelegramConnector

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "ingestion"


class _FakeMessage:
    def __init__(self, raw: dict[str, Any]) -> None:
        self.id = raw["id"]
        self.date = datetime.fromisoformat(raw["date"])
        self.message = raw["message"]
        self._sender_username = raw.get("sender_username")

    async def get_sender(self) -> SimpleNamespace | None:
        if self._sender_username is None:
            return None
        return SimpleNamespace(username=self._sender_username)


class _FakeTelegramClient:
    def __init__(self, messages: list[_FakeMessage], *, raise_auth_error: bool = False) -> None:
        self._messages = messages
        self._raise_auth_error = raise_auth_error

    def __call__(self, session: object, api_id: int, api_hash: str) -> _FakeTelegramClient:
        return self

    async def __aenter__(self) -> _FakeTelegramClient:
        if self._raise_auth_error:
            raise RuntimeError("AuthKeyUnregisteredError: auth key not registered (invented)")
        return self

    async def __aexit__(self, *exc_info: object) -> bool:
        return False

    async def get_entity(self, channel: str) -> str:
        return channel

    async def iter_messages(
        self, entity: str, limit: int = 200
    ) -> AsyncIterator[_FakeMessage]:
        for message in self._messages[:limit]:
            yield message


def _load_messages() -> list[_FakeMessage]:
    raw = json.loads((FIXTURES / "telegram_messages.json").read_text(encoding="utf-8"))
    return [_FakeMessage(r) for r in raw]


def _patch_telethon(monkeypatch: pytest.MonkeyPatch, client: _FakeTelegramClient) -> None:
    import telethon
    import telethon.sessions

    monkeypatch.setattr(telethon, "TelegramClient", client)
    # The real StringSession validates its input's format; the fake client
    # ignores the session object entirely, so a passthrough stand-in is enough.
    monkeypatch.setattr(telethon.sessions, "StringSession", lambda string: string)


def _connector(*, salt: str, enabled: bool = True) -> TelegramConnector:
    return TelegramConnector(
        source_id=uuid4(),
        channel="@example_public_channel",
        salt=salt,
        api_id="12345" if enabled else None,
        api_hash="fakehash" if enabled else None,
        session_string="fake-session-string" if enabled else None,
    )


async def test_telegram_connector_normal_page(
    test_salt: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _patch_telethon(monkeypatch, _FakeTelegramClient(_load_messages()))
    connector = _connector(salt=test_salt)
    items = await connector.fetch(datetime(2020, 1, 1, tzinfo=UTC))
    # Message 1000 (empty text) is dropped; 999 and 1001 have real content.
    assert {i.external_id for i in items} == {"1001", "999"}


async def test_telegram_connector_respects_since_newest_first(
    test_salt: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _patch_telethon(monkeypatch, _FakeTelegramClient(_load_messages()))
    connector = _connector(salt=test_salt)
    items = await connector.fetch(datetime(2026, 1, 6, 0, 0, tzinfo=UTC))
    assert {i.external_id for i in items} == {"1001"}


async def test_telegram_connector_disabled_without_credentials(test_salt: str) -> None:
    connector = _connector(salt=test_salt, enabled=False)
    assert connector.enabled is False
    items = await connector.fetch(datetime(2020, 1, 1, tzinfo=UTC))
    assert items == []


async def test_telegram_connector_empty_result(
    test_salt: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _patch_telethon(monkeypatch, _FakeTelegramClient([]))
    connector = _connector(salt=test_salt)
    items = await connector.fetch(datetime(2020, 1, 1, tzinfo=UTC))
    assert items == []


async def test_telegram_connector_malformed_message_is_dropped(
    test_salt: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    messages = [_FakeMessage({"id": 5, "date": "2026-01-06T08:00:00+00:00", "message": ""})]
    _patch_telethon(monkeypatch, _FakeTelegramClient(messages))
    connector = _connector(salt=test_salt)
    items = await connector.fetch(datetime(2020, 1, 1, tzinfo=UTC))
    assert items == []


async def test_telegram_connector_flood_wait_propagates_for_task_level_handling(
    test_salt: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Telegram's rate limiting (FloodWaitError) isn't swallowed here: like the
    RSS connector's 429 and the Reddit/YouTube connectors' auth errors, it's
    left to propagate so `worker.tasks.ingest.ingest_source` can record it as
    that source's `last_error` without crashing the rest of the fan-out.
    """
    from telethon.errors import FloodWaitError

    class _FloodingClient(_FakeTelegramClient):
        async def iter_messages(
            self, entity: str, limit: int = 200
        ) -> AsyncIterator[_FakeMessage]:
            raise FloodWaitError(request=None)
            yield  # pragma: no cover - makes this an async generator

    _patch_telethon(monkeypatch, _FloodingClient([]))
    connector = _connector(salt=test_salt)
    with pytest.raises(FloodWaitError):
        await connector.fetch(datetime(2020, 1, 1, tzinfo=UTC))


async def test_telegram_connector_auth_failure_raises(
    test_salt: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _patch_telethon(monkeypatch, _FakeTelegramClient([], raise_auth_error=True))
    connector = _connector(salt=test_salt)
    with pytest.raises(RuntimeError, match="AuthKeyUnregisteredError"):
        await connector.fetch(datetime(2020, 1, 1, tzinfo=UTC))


async def test_telegram_connector_never_leaks_raw_display_name(
    test_salt: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _patch_telethon(monkeypatch, _FakeTelegramClient(_load_messages()))
    connector = _connector(salt=test_salt)
    items = await connector.fetch(datetime(2020, 1, 1, tzinfo=UTC))
    dumped = "\n".join(i.model_dump_json() for i in items)
    assert "invented_public_channel" not in dumped
