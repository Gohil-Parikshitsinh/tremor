from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

from worker.ingestion.build import build_raw_item
from worker.ingestion.hashing import hash_author_handle


def test_build_raw_item_happy_path() -> None:
    source_id = uuid4()
    now = datetime.now(UTC)
    item = build_raw_item(
        source_id=source_id,
        external_id="ext-1",
        url="https://example.test/a",
        author_handle="some_real_handle",
        raw_text="<p>Hello @someone, nice day</p>",
        published_at=now,
        collected_at=now,
        salt="s1",
    )
    assert item is not None
    assert item.source_id == source_id
    assert item.external_id == "ext-1"
    assert item.text == "Hello @user, nice day"
    assert item.language == "en"
    assert item.author_handle_hash == hash_author_handle("some_real_handle", salt="s1")
    assert "some_real_handle" not in item.model_dump_json()


def test_build_raw_item_no_author_handle_leaves_hash_none() -> None:
    now = datetime.now(UTC)
    item = build_raw_item(
        source_id=uuid4(),
        external_id="ext-2",
        url=None,
        author_handle=None,
        raw_text="Routine civic update about road repairs",
        published_at=now,
        collected_at=now,
        salt="s1",
    )
    assert item is not None
    assert item.author_handle_hash is None


def test_build_raw_item_drops_empty_text() -> None:
    now = datetime.now(UTC)
    item = build_raw_item(
        source_id=uuid4(),
        external_id="ext-3",
        url=None,
        author_handle="x",
        raw_text="   <br/>   ",
        published_at=now,
        collected_at=now,
        salt="s1",
    )
    assert item is None


def test_build_raw_item_drops_unsupported_language() -> None:
    now = datetime.now(UTC)
    item = build_raw_item(
        source_id=uuid4(),
        external_id="ext-4",
        url=None,
        author_handle="x",
        raw_text="Le gouvernement a annoncé de nouvelles mesures pour la ville aujourd'hui",
        published_at=now,
        collected_at=now,
        salt="s1",
    )
    assert item is None


def test_build_raw_item_same_text_yields_same_content_hash_different_ids() -> None:
    now = datetime.now(UTC)
    item_a = build_raw_item(
        source_id=uuid4(),
        external_id="ext-5",
        url=None,
        author_handle=None,
        raw_text="Repeated viral text about a rumour",
        published_at=now,
        collected_at=now,
        salt="s1",
    )
    item_b = build_raw_item(
        source_id=uuid4(),
        external_id="ext-6",
        url=None,
        author_handle=None,
        raw_text="Repeated viral text about a rumour",
        published_at=now,
        collected_at=now,
        salt="s1",
    )
    assert item_a is not None and item_b is not None
    assert item_a.content_hash == item_b.content_hash
    assert item_a.id != item_b.id


# --- Phase A2 --- `language_override` (used by GdeltConnector; see
# docs/DECISIONS.md PA2-002) ---


def test_build_raw_item_language_override_bypasses_detection() -> None:
    now = datetime.now(UTC)
    # Normal detection would drop this (French), but the override wins.
    item = build_raw_item(
        source_id=uuid4(),
        external_id="ext-7",
        url=None,
        author_handle=None,
        raw_text="Le gouvernement a annoncé de nouvelles mesures pour la ville",
        published_at=now,
        collected_at=now,
        salt="s1",
        language_override="gu",
    )
    assert item is not None
    assert item.language == "gu"


def test_build_raw_item_hashes_down_an_over_length_external_id() -> None:
    now = datetime.now(UTC)
    # Mirrors a real Google News RSS <guid>: a long opaque token well past
    # raw_items.external_id's VARCHAR(300) (see docs/DECISIONS.md PA2-009).
    long_id = "CBMi" + ("x" * 400)
    item = build_raw_item(
        source_id=uuid4(),
        external_id=long_id,
        url=None,
        author_handle=None,
        raw_text="A routine headline from a feed with very long guids",
        published_at=now,
        collected_at=now,
        salt="s1",
    )
    assert item is not None
    assert len(item.external_id) <= 300
    assert item.external_id.startswith("sha256:")
    # Deterministic: the same long id always maps to the same stored value.
    item_again = build_raw_item(
        source_id=item.source_id,
        external_id=long_id,
        url=None,
        author_handle=None,
        raw_text="A different headline, same guid",
        published_at=now,
        collected_at=now,
        salt="s1",
    )
    assert item_again is not None
    assert item_again.external_id == item.external_id


def test_build_raw_item_without_override_keeps_existing_detection_behaviour() -> None:
    now = datetime.now(UTC)
    item = build_raw_item(
        source_id=uuid4(),
        external_id="ext-8",
        url=None,
        author_handle=None,
        raw_text="Routine civic update about road repairs",
        published_at=now,
        collected_at=now,
        salt="s1",
    )
    assert item is not None
    assert item.language == "en"
