"""Content hashing (de-duplication) and author-handle hashing (privacy).

`content_hash` is computed over a further-normalised copy of the text
(lowercased, URLs removed, whitespace collapsed) so the same post re-shared
verbatim across sources, or with a tracking query string tacked on, is still
recognised as a duplicate and stored once; `raw_items.content_hash`'s UNIQUE
constraint is the final guard against races (see `ingestion/store.py`).

`hash_author_handle` never stores a raw username/handle: only a salted SHA-256
leaves this module.
"""

from __future__ import annotations

import hashlib
import re

_URL_RE = re.compile(r"https?://\S+")
_WHITESPACE_RE = re.compile(r"\s+")


def _hash_normalise(text: str) -> str:
    without_urls = _URL_RE.sub("", text).lower()
    return _WHITESPACE_RE.sub(" ", without_urls).strip()


def compute_content_hash(text: str) -> str:
    normalised = _hash_normalise(text)
    return hashlib.sha256(normalised.encode("utf-8")).hexdigest()


def hash_author_handle(handle: str, *, salt: str) -> str:
    return hashlib.sha256(f"{salt}:{handle}".encode()).hexdigest()


# --- Phase A2 --- `raw_items.external_id`/`reference_articles` have no such
# column, but `sources`-adjacent `raw_items.external_id` is `VARCHAR(300)`;
# some real feeds (Google News RSS's opaque `<guid>` tokens observed live
# during this phase's own verification run routinely exceed that) would
# otherwise fail the insert outright. See docs/DECISIONS.md PA2-009.
_MAX_EXTERNAL_ID_LENGTH = 300


def safe_external_id(value: str) -> str:
    """Returns `value` unchanged if it fits `raw_items.external_id`'s column
    width, otherwise a deterministic, fixed-length hash of it (so the same
    source item always maps to the same stored `external_id`, preserving
    `(source_id, external_id)` de-duplication across repeated fetches)."""
    if len(value) <= _MAX_EXTERNAL_ID_LENGTH:
        return value
    return f"sha256:{hashlib.sha256(value.encode('utf-8')).hexdigest()}"
