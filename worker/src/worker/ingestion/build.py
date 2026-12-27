"""The one `RawItem`-building path every connector shares.

Every connector (real or `FixtureConnector`) calls `build_raw_item` so
normalisation, language detection, content hashing and author-handle hashing
are applied identically everywhere, and so no connector can accidentally let a
raw author identifier reach a `RawItem`.
"""

from __future__ import annotations

from datetime import datetime
from uuid import UUID, uuid4

from contracts.models import Language, RawItem

from worker.ingestion.hashing import compute_content_hash, hash_author_handle, safe_external_id
from worker.ingestion.language import detect_language
from worker.ingestion.text import normalise_text


def build_raw_item(
    *,
    source_id: UUID,
    external_id: str,
    url: str | None,
    author_handle: str | None,
    raw_text: str,
    published_at: datetime,
    collected_at: datetime,
    salt: str,
    language_override: Language | None = None,
) -> RawItem | None:
    """Build a `RawItem`, or return `None` if it should be dropped.

    An item is dropped (not stored, not handed to enrichment) when it has no
    text left after normalisation, or when `detect_language` can't map it to a
    supported `Language`. Callers are expected to count drops for their own
    logging (see each connector's `fetch`).

    `language_override`: Phase A2's `GdeltConnector` passes this (skipping
    `detect_language` entirely) because GDELT reports each article's own
    source language, which is more reliable for short titles than running
    `detect_language` over them — see docs/DECISIONS.md PA2-002. Every other
    caller leaves this `None` and gets the existing script/heuristic
    detection, unchanged.
    """
    text = normalise_text(raw_text)
    if not text:
        return None

    language = language_override or detect_language(text)
    if language is None:
        return None

    return RawItem(
        id=uuid4(),
        source_id=source_id,
        external_id=safe_external_id(external_id),
        url=url,
        author_handle_hash=(
            hash_author_handle(author_handle, salt=salt) if author_handle else None
        ),
        text=text,
        language=language,
        published_at=published_at,
        collected_at=collected_at,
        content_hash=compute_content_hash(text),
    )
