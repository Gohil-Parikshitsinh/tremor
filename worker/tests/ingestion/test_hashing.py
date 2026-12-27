from __future__ import annotations

from worker.ingestion.hashing import compute_content_hash, hash_author_handle


def test_content_hash_is_deterministic() -> None:
    assert compute_content_hash("Hello world") == compute_content_hash("Hello world")


def test_content_hash_ignores_case_and_whitespace() -> None:
    assert compute_content_hash("Hello   World") == compute_content_hash("hello world")


def test_content_hash_ignores_urls() -> None:
    a = compute_content_hash("Check this out https://example.test/a/b?c=1")
    b = compute_content_hash("Check this out")
    assert a == b


def test_content_hash_differs_for_different_text() -> None:
    assert compute_content_hash("abc") != compute_content_hash("xyz")


def test_hash_author_handle_is_salted_sha256_not_raw_handle() -> None:
    hashed = hash_author_handle("real_user_name", salt="s1")
    assert hashed != "real_user_name"
    assert len(hashed) == 64  # hex sha256
    assert hash_author_handle("real_user_name", salt="s1") == hashed


def test_hash_author_handle_differs_per_salt() -> None:
    assert hash_author_handle("same_handle", salt="s1") != hash_author_handle(
        "same_handle", salt="s2"
    )
