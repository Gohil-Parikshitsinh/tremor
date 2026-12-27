from __future__ import annotations

from worker.ingestion.text import collapse_whitespace, normalise_text, strip_html, strip_mentions


def test_strip_html_removes_tags_and_decodes_entities() -> None:
    # strip_html only removes tags/decodes entities; collapse_whitespace (or
    # normalise_text, which chains both) handles the leftover surrounding
    # whitespace a removed block tag leaves behind.
    assert strip_html("<p>Hello &amp; welcome</p>").strip() == "Hello & welcome"


def test_collapse_whitespace() -> None:
    assert collapse_whitespace("a   b\n\tc") == "a b c"


def test_strip_mentions_redacts_handles() -> None:
    assert strip_mentions("hey @someone and @another_1 look") == "hey @user and @user look"


def test_strip_mentions_leaves_non_mention_at_signs() -> None:
    # An email-shaped string has no word boundary issue here; this just checks
    # we don't explode on an "@" with no following word character.
    assert strip_mentions("contact us @ the office") == "contact us @ the office"


def test_normalise_text_full_pipeline() -> None:
    raw = "<b>Breaking:</b> @someone said &quot;hello&quot;   now"
    assert normalise_text(raw) == 'Breaking: @user said "hello" now'


def test_normalise_text_empty_input_is_empty() -> None:
    assert normalise_text("   ") == ""


def test_normalise_text_very_long_text_is_handled() -> None:
    raw = "word " * 20000
    result = normalise_text(raw)
    assert result == "word " * 19999 + "word"
    assert len(result) > 90000
