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
