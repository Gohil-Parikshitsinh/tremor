"""Text normalisation shared by every connector.

Every connector builds its `RawItem.text` through `normalise_text` so the same
cleaning rules (HTML stripped, whitespace collapsed, @mentions redacted) apply
regardless of source type.
"""

from __future__ import annotations

import html
import re

_HTML_TAG_RE = re.compile(r"<[^>]+>")
_WHITESPACE_RE = re.compile(r"\s+")
_MENTION_RE = re.compile(r"@\w+")


def strip_html(raw: str) -> str:
    """Decode HTML entities and drop tags, leaving plain text."""
    text = html.unescape(raw)
    text = _HTML_TAG_RE.sub(" ", text)
    return text


def collapse_whitespace(text: str) -> str:
    return _WHITESPACE_RE.sub(" ", text).strip()


def strip_mentions(text: str) -> str:
    """Replace every @handle with the fixed placeholder `@user` (privacy rule)."""
    return _MENTION_RE.sub("@user", text)


def normalise_text(raw: str) -> str:
    """Full normalisation pipeline used to build every stored `RawItem.text`."""
    text = strip_html(raw)
    text = strip_mentions(text)
    text = collapse_whitespace(text)
    return text
