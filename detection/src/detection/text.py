"""Script-agnostic sentence splitting, no NLP model.

Used only for titles/summaries (`detection.stories`): titles/summaries are
produced without an LLM (the verification agents come later), so sentence
boundaries have to come from plain punctuation that English, Hindi and
Gujarati all use: '.', '!', '?', plus the Devanagari/Gujarati danda '।' and
double danda '॥' (both scripts reuse Devanagari punctuation).
"""

from __future__ import annotations

import re

_SENTENCE_BOUNDARY = re.compile(r"(?<=[.!?।॥])\s+")


def split_sentences(text: str) -> list[str]:
    """Split `text` into trimmed, non-empty sentences, preserving script/language."""
    stripped = text.strip()
    if not stripped:
        return []
    parts = _SENTENCE_BOUNDARY.split(stripped)
    return [p.strip() for p in parts if p.strip()]


def first_sentence(text: str, max_chars: int) -> str:
    """The first sentence of `text`, trimmed to `max_chars` (word boundary where possible)."""
    sentences = split_sentences(text)
    candidate = sentences[0] if sentences else text.strip()
    if len(candidate) <= max_chars:
        return candidate
    truncated = candidate[:max_chars]
    # Prefer breaking on whitespace so we don't cut a word (or a multi-byte
    # grapheme cluster) in half, but only if that doesn't throw away most of
    # the budget (a single very long "word" is rare but possible).
    last_space = truncated.rfind(" ")
    if last_space > max_chars * 0.6:
        truncated = truncated[:last_space]
    return truncated.rstrip() + "…"
