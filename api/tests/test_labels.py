from __future__ import annotations

from collections.abc import AsyncGenerator, Callable, Generator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

import pytest
import sqlalchemy as sa
from api.models.audit_log import AuditLog
from api.models.label import Label as LabelRow
from api.models.raw_item import RawItem as RawItemRow
from api.models.source import Source as SourceRow
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

SAMPLES_DIR = Path("eval/labelling/samples")


@pytest.fixture
async def unlabelled_item(db_session: AsyncSession) -> AsyncGenerator[RawItemRow]:
    source = SourceRow(id=uuid4(), type="rss", name="Test source for api/tests", active=True)
    db_session.add(source)
    await db_session.commit()

    item = RawItemRow(
        id=uuid4(),
        source_id=source.id,
        external_id=f"test-{uuid4()}",
        text="A synthetic test item for the labelling endpoints.",
        language="en",
        # Oldest publish time in the table, so GET /v1/labels/next (ascending
        # order) is very likely to pick this one first.
        published_at=datetime(2000, 1, 1, tzinfo=UTC),
        content_hash=f"test-hash-{uuid4()}",
    )
    db_session.add(item)
    await db_session.commit()
    try:
        yield item
    finally:
        await db_session.execute(sa.delete(LabelRow).where(LabelRow.item_id == item.id))
        await db_session.delete(item)
        await db_session.delete(source)
        await db_session.commit()


@pytest.fixture
async def three_items(
    db_session: AsyncSession,
) -> AsyncGenerator[tuple[SourceRow, list[RawItemRow]]]:
    """Three items spanning two languages/source types, for filter tests."""
    rss_source = SourceRow(id=uuid4(), type="rss", name="Filter test rss source", active=True)
    telegram_source = SourceRow(
        id=uuid4(), type="telegram", name="Filter test telegram source", active=True
    )
    db_session.add_all([rss_source, telegram_source])
    await db_session.commit()

    base = datetime(2001, 1, 1, tzinfo=UTC)
    items = [
        RawItemRow(
            id=uuid4(),
            source_id=rss_source.id,
            external_id=f"filtertest-en-{uuid4()}",
            text="An English item from the rss source.",
            language="en",
            published_at=base,
            content_hash=f"filtertest-hash-{uuid4()}",
        ),
        RawItemRow(
            id=uuid4(),
            source_id=telegram_source.id,
            external_id=f"filtertest-gu-{uuid4()}",
            text="A Gujarati item from the telegram source.",
            language="gu",
            published_at=base + timedelta(minutes=1),
            content_hash=f"filtertest-hash-{uuid4()}",
        ),
        RawItemRow(
            id=uuid4(),
            source_id=rss_source.id,
            external_id=f"filtertest-hi-{uuid4()}",
            text="A Hindi item from the rss source.",
            language="hi",
            published_at=base + timedelta(minutes=2),
            content_hash=f"filtertest-hash-{uuid4()}",
        ),
    ]
    db_session.add_all(items)
    await db_session.commit()
    try:
        yield rss_source, items
    finally:
        for item in items:
            await db_session.execute(sa.delete(LabelRow).where(LabelRow.item_id == item.id))
            await db_session.delete(item)
        await db_session.delete(rss_source)
        await db_session.delete(telegram_source)
        await db_session.commit()


SampleFileFactory = Callable[[str, list[tuple[UUID, str]]], None]


@pytest.fixture
def sample_file() -> Generator[SampleFileFactory]:
    """Writes a real `eval/labelling/samples/<name>.txt` and deletes it after."""
    created: list[Path] = []

    def _write(name: str, rows: list[tuple[UUID, str]]) -> None:
        SAMPLES_DIR.mkdir(parents=True, exist_ok=True)
        path = SAMPLES_DIR / f"{name}.txt"
        lines = ["# test sample, not a real eval/labelling/sample.py run\n"]
        lines += [f"{item_id} {stratum}\n" for item_id, stratum in rows]
        path.write_text("".join(lines), encoding="utf-8")
        created.append(path)

    yield _write

    for path in created:
        path.unlink(missing_ok=True)


async def test_labels_next_returns_unlabelled_item(
    client: AsyncClient, unlabelled_item: RawItemRow
) -> None:
    response = await client.get("/v1/labels/next")
    assert response.status_code == 200
    assert response.json()["id"] == str(unlabelled_item.id)


async def test_create_label_then_item_is_no_longer_next(
    client: AsyncClient, unlabelled_item: RawItemRow
) -> None:
    create_response = await client.post(
        "/v1/labels",
        json={
            "item_id": str(unlabelled_item.id),
            "label": "normal",
            "labeller": "labeller@example.test",
            "notes": "looks routine",
        },
    )
    assert create_response.status_code == 201
    assert create_response.json()["label"] == "normal"

    next_response = await client.get("/v1/labels/next")
    assert next_response.status_code in (200, 404)
    if next_response.status_code == 200:
        assert next_response.json()["id"] != str(unlabelled_item.id)


# --- severity / request validation ---------------------------------------


async def test_create_label_rumour_requires_severity(
    client: AsyncClient, unlabelled_item: RawItemRow
) -> None:
    response = await client.post(
        "/v1/labels",
        json={
            "item_id": str(unlabelled_item.id),
            "label": "rumour",
            "labeller": "labeller@example.test",
        },
    )
    assert response.status_code == 422


async def test_create_label_normal_rejects_severity(
    client: AsyncClient, unlabelled_item: RawItemRow
) -> None:
    response = await client.post(
        "/v1/labels",
        json={
            "item_id": str(unlabelled_item.id),
            "label": "normal",
            "severity": "low",
            "labeller": "labeller@example.test",
        },
    )
    assert response.status_code == 422


async def test_create_label_rumour_with_severity_succeeds(
    client: AsyncClient, unlabelled_item: RawItemRow
) -> None:
    response = await client.post(
        "/v1/labels",
        json={
            "item_id": str(unlabelled_item.id),
            "label": "rumour",
            "severity": "high",
            "labeller": "labeller@example.test",
        },
    )
    assert response.status_code == 201
    assert response.json()["severity"] == "high"


async def test_create_label_empty_labeller_rejected(
    client: AsyncClient, unlabelled_item: RawItemRow
) -> None:
    response = await client.post(
        "/v1/labels",
        json={"item_id": str(unlabelled_item.id), "label": "normal", "labeller": ""},
    )
    assert response.status_code == 422


async def test_create_label_notes_too_long_rejected(
    client: AsyncClient, unlabelled_item: RawItemRow
) -> None:
    response = await client.post(
        "/v1/labels",
        json={
            "item_id": str(unlabelled_item.id),
            "label": "normal",
            "labeller": "labeller@example.test",
            "notes": "x" * 1001,
        },
    )
    assert response.status_code == 422


# --- per-labeller /next ----------------------------------------------------


async def test_labels_next_per_labeller_allows_second_pass(
    client: AsyncClient, unlabelled_item: RawItemRow
) -> None:
    first = await client.post(
        "/v1/labels",
        json={
            "item_id": str(unlabelled_item.id),
            "label": "normal",
            "labeller": "alice",
        },
    )
    assert first.status_code == 201

    # Without `labeller`, this item (now labelled by alice) must not be
    # treated as the global next-unlabelled item for an unqualified caller
    # when it is the only item left for alice... but it CAN still be served
    # to a *different* labeller for agreement checking.
    bob_next = await client.get("/v1/labels/next", params={"labeller": "bob", "exclude": ""})
    assert bob_next.status_code == 200
    assert bob_next.json()["id"] == str(unlabelled_item.id)

    second = await client.post(
        "/v1/labels",
        json={
            "item_id": str(unlabelled_item.id),
            "label": "normal",
            "labeller": "bob",
        },
    )
    assert second.status_code == 201

    # Now both alice and bob have labelled it; asking again for either must
    # not return this item.
    alice_next = await client.get("/v1/labels/next", params={"labeller": "alice"})
    assert alice_next.status_code in (200, 404)
    if alice_next.status_code == 200:
        assert alice_next.json()["id"] != str(unlabelled_item.id)


async def test_labels_next_exclude_skips_item(
    client: AsyncClient, unlabelled_item: RawItemRow
) -> None:
    response = await client.get(
        "/v1/labels/next", params={"exclude": str(unlabelled_item.id)}
    )
    assert response.status_code in (200, 404)
    if response.status_code == 200:
        assert response.json()["id"] != str(unlabelled_item.id)


# --- filters on /next and /items -------------------------------------------


async def test_labels_next_language_filter(
    client: AsyncClient, three_items: tuple[SourceRow, list[RawItemRow]]
) -> None:
    _source, items = three_items
    gu_item = next(i for i in items if i.language == "gu")
    response = await client.get(
        "/v1/labels/next",
        params={
            "language": "gu",
            "exclude": ",".join(str(i.id) for i in items if i.id != gu_item.id),
        },
    )
    assert response.status_code == 200
    assert response.json()["id"] == str(gu_item.id)
    assert response.json()["language"] == "gu"


async def test_labels_next_source_type_filter(
    client: AsyncClient, three_items: tuple[SourceRow, list[RawItemRow]]
) -> None:
    _source, items = three_items
    telegram_item = next(i for i in items if i.language == "gu")  # the telegram-sourced one
    response = await client.get(
        "/v1/labels/next",
        params={
            "source_type": "telegram",
            "exclude": ",".join(str(i.id) for i in items if i.id != telegram_item.id),
        },
    )
    assert response.status_code == 200
    assert response.json()["id"] == str(telegram_item.id)


async def test_items_language_filter(
    client: AsyncClient, three_items: tuple[SourceRow, list[RawItemRow]]
) -> None:
    _source, items = three_items
    response = await client.get("/v1/items", params={"language": "hi", "limit": 200})
    assert response.status_code == 200
    body = response.json()
    hi_item = next(i for i in items if i.language == "hi")
    ids = {row["id"] for row in body["items"]}
    assert str(hi_item.id) in ids
    assert all(row["language"] == "hi" for row in body["items"])


async def test_items_source_type_filter(
    client: AsyncClient, three_items: tuple[SourceRow, list[RawItemRow]]
) -> None:
    _source, items = three_items
    response = await client.get("/v1/items", params={"source_type": "telegram", "limit": 200})
    assert response.status_code == 200
    body = response.json()
    telegram_item = next(i for i in items if i.language == "gu")
    ids = {row["id"] for row in body["items"]}
    assert str(telegram_item.id) in ids


async def test_items_unlabelled_only_filter(
    client: AsyncClient, unlabelled_item: RawItemRow
) -> None:
    create_response = await client.post(
        "/v1/labels",
        json={"item_id": str(unlabelled_item.id), "label": "normal", "labeller": "carol"},
    )
    assert create_response.status_code == 201

    response = await client.get("/v1/items", params={"unlabelled_only": True, "limit": 200})
    assert response.status_code == 200
    ids = {row["id"] for row in response.json()["items"]}
    assert str(unlabelled_item.id) not in ids


# --- sample-driven /next and /progress -------------------------------------


async def test_labels_next_sample_order(
    client: AsyncClient,
    three_items: tuple[SourceRow, list[RawItemRow]],
    sample_file: SampleFileFactory,
) -> None:
    _source, items = three_items
    # Deliberately out of published_at order, to prove /next follows the
    # sample file's order rather than the usual oldest-first ordering.
    ordered = [items[2], items[0], items[1]]
    sample_file("test-order", [(i.id, "random") for i in ordered])

    response = await client.get("/v1/labels/next", params={"sample": "test-order"})
    assert response.status_code == 200
    assert response.json()["id"] == str(ordered[0].id)


async def test_labels_next_sample_missing_is_404(client: AsyncClient) -> None:
    response = await client.get("/v1/labels/next", params={"sample": "does-not-exist"})
    assert response.status_code == 404


async def test_labels_progress_counts(
    client: AsyncClient,
    three_items: tuple[SourceRow, list[RawItemRow]],
    sample_file: SampleFileFactory,
    db_session: AsyncSession,
) -> None:
    _source, items = three_items
    sample_file("test-progress", [(i.id, "random") for i in items])

    await client.post(
        "/v1/labels",
        json={
            "item_id": str(items[0].id),
            "label": "rumour",
            "severity": "high",
            "labeller": "dana",
        },
    )
    await client.post(
        "/v1/labels",
        json={"item_id": str(items[1].id), "label": "normal", "labeller": "dana"},
    )

    response = await client.get(
        "/v1/labels/progress", params={"labeller": "dana", "sample": "test-progress"}
    )
    assert response.status_code == 200
    body = response.json()
    assert body["sample_total"] == 3
    assert body["labelled"] == 2
    assert body["sample_remaining"] == 1
    assert body["by_label"]["rumour"] == 1
    assert body["by_label"]["normal"] == 1
    assert body["by_language"]["en"] == 1

    # cleanup the labels this test created directly (not via a fixture,
    # since they're keyed by sample-scoped item ids from `three_items`)
    await db_session.execute(sa.delete(LabelRow).where(LabelRow.item_id == items[0].id))
    await db_session.execute(sa.delete(LabelRow).where(LabelRow.item_id == items[1].id))
    await db_session.commit()


# --- undo / delete ----------------------------------------------------------


async def test_delete_label_wrong_labeller_forbidden(
    client: AsyncClient, unlabelled_item: RawItemRow, db_session: AsyncSession
) -> None:
    create_response = await client.post(
        "/v1/labels",
        json={"item_id": str(unlabelled_item.id), "label": "normal", "labeller": "erin"},
    )
    label_id = create_response.json()["id"]

    forbidden = await client.delete(f"/v1/labels/{label_id}", params={"labeller": "mallory"})
    assert forbidden.status_code == 403

    # the label must still exist
    still_there = await db_session.get(LabelRow, create_response.json()["id"])
    assert still_there is not None


async def test_delete_label_undo_succeeds_and_audit_logged(
    client: AsyncClient, unlabelled_item: RawItemRow, db_session: AsyncSession
) -> None:
    create_response = await client.post(
        "/v1/labels",
        json={"item_id": str(unlabelled_item.id), "label": "normal", "labeller": "erin"},
    )
    label_id = create_response.json()["id"]

    response = await client.delete(f"/v1/labels/{label_id}", params={"labeller": "erin"})
    assert response.status_code == 204

    gone = await db_session.get(LabelRow, label_id)
    assert gone is None

    audit_stmt = sa.select(AuditLog).where(AuditLog.entity_id == label_id)
    audit_row = (await db_session.execute(audit_stmt)).scalars().first()
    assert audit_row is not None
    assert audit_row.actor == "erin"
    assert audit_row.action == "label.delete"
    await db_session.delete(audit_row)
    await db_session.commit()


async def test_delete_label_not_found(client: AsyncClient) -> None:
    response = await client.delete(f"/v1/labels/{uuid4()}", params={"labeller": "erin"})
    assert response.status_code == 404


# --- export ------------------------------------------------------------


async def test_export_jsonl_has_no_author_field(
    client: AsyncClient, unlabelled_item: RawItemRow
) -> None:
    create_response = await client.post(
        "/v1/labels",
        json={"item_id": str(unlabelled_item.id), "label": "normal", "labeller": "frank"},
    )
    assert create_response.status_code == 201

    response = await client.get("/v1/labels/export", params={"format": "jsonl"})
    assert response.status_code == 200
    body = response.text
    assert str(unlabelled_item.id) in body

    forbidden_substrings = ("author", "handle")
    lowered = body.lower()
    for term in forbidden_substrings:
        assert term not in lowered, f"export leaked {term!r}: {body!r}"


async def test_export_csv_has_header_and_no_author_field(
    client: AsyncClient, unlabelled_item: RawItemRow
) -> None:
    create_response = await client.post(
        "/v1/labels",
        json={"item_id": str(unlabelled_item.id), "label": "normal", "labeller": "frank"},
    )
    assert create_response.status_code == 201

    response = await client.get("/v1/labels/export", params={"format": "csv"})
    assert response.status_code == 200
    lines = response.text.splitlines()
    header = lines[0].split(",")
    assert header == [
        "item_id",
        "text",
        "language",
        "source_type",
        "label",
        "severity",
        "labeller",
        "notes",
        "created_at",
        "stratum",
    ]
    assert "author" not in response.text.lower()
    assert "handle" not in response.text.lower()


async def test_export_sample_scopes_rows_and_fills_stratum(
    client: AsyncClient,
    three_items: tuple[SourceRow, list[RawItemRow]],
    sample_file: SampleFileFactory,
    db_session: AsyncSession,
) -> None:
    _source, items = three_items
    sample_file("test-export", [(items[0].id, "flagged"), (items[1].id, "random")])

    await client.post(
        "/v1/labels",
        json={
            "item_id": str(items[0].id),
            "label": "tension",
            "severity": "medium",
            "labeller": "gail",
        },
    )
    await client.post(
        "/v1/labels",
        json={"item_id": str(items[2].id), "label": "normal", "labeller": "gail"},
    )

    response = await client.get(
        "/v1/labels/export", params={"format": "jsonl", "sample": "test-export"}
    )
    assert response.status_code == 200
    import json

    rows = [json.loads(line) for line in response.text.splitlines() if line.strip()]
    ids = {row["item_id"] for row in rows}
    # items[2] has a label but isn't in the sample, so it must be excluded.
    assert str(items[2].id) not in ids
    assert str(items[0].id) in ids
    matched = next(row for row in rows if row["item_id"] == str(items[0].id))
    assert matched["stratum"] == "flagged"

    await db_session.execute(sa.delete(LabelRow).where(LabelRow.item_id == items[0].id))
    await db_session.execute(sa.delete(LabelRow).where(LabelRow.item_id == items[2].id))
    await db_session.commit()


async def test_export_sample_missing_is_404(client: AsyncClient) -> None:
    response = await client.get(
        "/v1/labels/export", params={"format": "jsonl", "sample": "does-not-exist"}
    )
    assert response.status_code == 404
