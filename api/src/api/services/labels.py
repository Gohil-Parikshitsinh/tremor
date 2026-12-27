from __future__ import annotations

import csv
import io
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

import sqlalchemy as sa
from contracts.models import Label, Language, SourceType
from sqlalchemy.ext.asyncio import AsyncSession

from api.core.config import get_settings
from api.models.audit_log import AuditLog
from api.models.label import Label as LabelRow
from api.models.raw_item import RawItem as RawItemRow
from api.models.source import Source as SourceRow
from api.schemas.labels import LabelCounts, LabelItem, ProgressResponse
from api.schemas.requests import LabelCreateRequest
from api.services.converters import label_to_model


def _to_label_item(row: RawItemRow, source_type: str) -> LabelItem:
    return LabelItem(
        id=row.id,
        source_id=row.source_id,
        source_type=source_type,  # type: ignore[arg-type]
        external_id=row.external_id,
        url=row.url,
        text=row.text,
        language=row.language,  # type: ignore[arg-type]
        published_at=row.published_at,
        collected_at=row.collected_at,
    )


class SampleNotFoundError(Exception):
    """Raised when a `sample` query param names a file that doesn't exist."""


def _sample_path(name: str) -> Path:
    # A bare filename only: reject anything that could escape the samples
    # directory (path separators, `..`) before it ever reaches the filesystem.
    if "/" in name or "\\" in name or name in ("", ".", ".."):
        raise SampleNotFoundError(name)
    return Path(get_settings().label_samples_dir) / f"{name}.txt"


def read_sample(name: str) -> list[tuple[UUID, str]]:
    """Read `<name>.txt` as written by `eval/labelling/sample.py`.

    Format: one `<item-id> <stratum>` pair per line, in sample order; blank
    lines and lines starting with `#` (the header's exact-parameters comment)
    are ignored.
    """
    path = _sample_path(name)
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise SampleNotFoundError(name) from exc

    rows: list[tuple[UUID, str]] = []
    for line in raw.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if len(parts) != 2:
            continue
        item_id, stratum = parts
        rows.append((UUID(item_id), stratum))
    return rows


async def create_label(session: AsyncSession, payload: LabelCreateRequest) -> Label:
    row = LabelRow(
        item_id=payload.item_id,
        label=payload.label,
        severity=payload.severity,
        labeller=payload.labeller,
        notes=payload.notes,
    )
    session.add(row)
    await session.commit()
    await session.refresh(row)
    return label_to_model(row)


async def next_unlabelled_item(
    session: AsyncSession,
    *,
    labeller: str | None = None,
    sample: str | None = None,
    language: Language | None = None,
    source_type: SourceType | None = None,
    exclude: list[UUID] | None = None,
) -> LabelItem | None:
    exclude_set = set(exclude or [])

    if sample is not None:
        return await _next_from_sample(
            session,
            sample=sample,
            labeller=labeller,
            language=language,
            source_type=source_type,
            exclude_set=exclude_set,
        )

    filters: list[sa.ColumnElement[bool]] = []
    if language is not None:
        filters.append(RawItemRow.language == language)
    if source_type is not None:
        filters.append(SourceRow.type == source_type)
    if exclude_set:
        filters.append(RawItemRow.id.notin_(exclude_set))

    if labeller is not None:
        not_labelled_by = ~sa.exists(
            sa.select(LabelRow.id).where(
                LabelRow.item_id == RawItemRow.id, LabelRow.labeller == labeller
            )
        )
        filters.append(not_labelled_by)
    else:
        filters.append(
            ~sa.exists(sa.select(LabelRow.id).where(LabelRow.item_id == RawItemRow.id))
        )

    stmt = (
        sa.select(RawItemRow, SourceRow.type)
        .join(SourceRow, SourceRow.id == RawItemRow.source_id)
        .where(*filters)
        .order_by(RawItemRow.published_at.asc())
        .limit(1)
    )
    row = (await session.execute(stmt)).first()
    return _to_label_item(row[0], row[1]) if row is not None else None


async def _next_from_sample(
    session: AsyncSession,
    *,
    sample: str,
    labeller: str | None,
    language: Language | None,
    source_type: SourceType | None,
    exclude_set: set[UUID],
) -> LabelItem | None:
    sample_rows = read_sample(sample)
    order_index = {item_id: i for i, (item_id, _stratum) in enumerate(sample_rows)}
    candidate_ids = [item_id for item_id, _stratum in sample_rows if item_id not in exclude_set]
    if not candidate_ids:
        return None

    filters: list[sa.ColumnElement[bool]] = [RawItemRow.id.in_(candidate_ids)]
    if language is not None:
        filters.append(RawItemRow.language == language)
    if source_type is not None:
        filters.append(SourceRow.type == source_type)
    if labeller is not None:
        filters.append(
            ~sa.exists(
                sa.select(LabelRow.id).where(
                    LabelRow.item_id == RawItemRow.id, LabelRow.labeller == labeller
                )
            )
        )

    stmt = (
        sa.select(RawItemRow, SourceRow.type)
        .join(SourceRow, SourceRow.id == RawItemRow.source_id)
        .where(*filters)
    )
    rows = (await session.execute(stmt)).all()
    if not rows:
        return None
    # Preserve the sample file's own order, not the order the DB returns rows in.
    best = min(rows, key=lambda row: order_index[row[0].id])
    return _to_label_item(best[0], best[1])


async def get_progress(
    session: AsyncSession, *, labeller: str | None = None, sample: str | None = None
) -> ProgressResponse:
    sample_rows = read_sample(sample) if sample is not None else None
    sample_ids = [item_id for item_id, _stratum in sample_rows] if sample_rows is not None else None

    label_filters: list[sa.ColumnElement[bool]] = []
    if labeller is not None:
        label_filters.append(LabelRow.labeller == labeller)
    if sample_ids is not None:
        label_filters.append(LabelRow.item_id.in_(sample_ids))

    stmt = (
        sa.select(
            LabelRow.item_id,
            LabelRow.label,
            RawItemRow.language,
            SourceRow.type,
        )
        .join(RawItemRow, RawItemRow.id == LabelRow.item_id)
        .join(SourceRow, SourceRow.id == RawItemRow.source_id)
        .where(*label_filters)
    )
    rows = (await session.execute(stmt)).all()

    labelled_item_ids = {row.item_id for row in rows}
    by_label = LabelCounts()
    by_language: dict[str, int] = {}
    by_source_type: dict[str, int] = {}
    for row in rows:
        setattr(by_label, row.label, getattr(by_label, row.label) + 1)
        by_language[row.language] = by_language.get(row.language, 0) + 1
        by_source_type[row.type] = by_source_type.get(row.type, 0) + 1

    if sample_ids is not None:
        scope = len(sample_ids)
        sample_total = len(sample_ids)
        sample_remaining = len({i for i in sample_ids} - labelled_item_ids)
    else:
        total_stmt = sa.select(sa.func.count()).select_from(RawItemRow)
        scope = (await session.execute(total_stmt)).scalar_one()
        sample_total = None
        sample_remaining = None

    labelled = len(labelled_item_ids)
    return ProgressResponse(
        scope=scope,
        labelled=labelled,
        remaining=max(scope - labelled, 0),
        by_label=by_label,
        by_language=by_language,
        by_source_type=by_source_type,
        sample=sample,
        sample_total=sample_total,
        sample_remaining=sample_remaining,
    )


class DeleteResult:
    DELETED = "deleted"
    NOT_FOUND = "not_found"
    FORBIDDEN = "forbidden"


async def delete_label(session: AsyncSession, label_id: UUID, *, labeller: str) -> str:
    row = await session.get(LabelRow, label_id)
    if row is None:
        return DeleteResult.NOT_FOUND
    if row.labeller != labeller:
        return DeleteResult.FORBIDDEN

    session.add(
        AuditLog(
            actor=labeller,
            action="label.delete",
            entity_type="label",
            entity_id=row.id,
            details={"item_id": str(row.item_id), "label": row.label, "severity": row.severity},
            created_at=datetime.now(UTC),
        )
    )
    await session.delete(row)
    await session.commit()
    return DeleteResult.DELETED


_EXPORT_FIELDS = (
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
)


async def export_rows(
    session: AsyncSession, *, sample: str | None = None
) -> AsyncIterator[dict[str, str | None]]:
    """Yield one dict per label row. Deliberately never selects an author field."""
    stratum_by_item: dict[UUID, str] = {}
    label_filters: list[sa.ColumnElement[bool]] = []
    if sample is not None:
        sample_rows = read_sample(sample)
        stratum_by_item = dict(sample_rows)
        label_filters.append(LabelRow.item_id.in_(list(stratum_by_item)))

    stmt = (
        sa.select(
            LabelRow.item_id,
            RawItemRow.text,
            RawItemRow.language,
            SourceRow.type,
            LabelRow.label,
            LabelRow.severity,
            LabelRow.labeller,
            LabelRow.notes,
            LabelRow.created_at,
        )
        .join(RawItemRow, RawItemRow.id == LabelRow.item_id)
        .join(SourceRow, SourceRow.id == RawItemRow.source_id)
        .where(*label_filters)
        .order_by(LabelRow.created_at.asc())
    )
    rows = (await session.execute(stmt)).all()
    for row in rows:
        yield {
            "item_id": str(row.item_id),
            "text": row.text,
            "language": row.language,
            "source_type": row.type,
            "label": row.label,
            "severity": row.severity,
            "labeller": row.labeller,
            "notes": row.notes,
            "created_at": row.created_at.isoformat(),
            "stratum": stratum_by_item.get(row.item_id),
        }


async def export_jsonl(session: AsyncSession, *, sample: str | None = None) -> AsyncIterator[str]:
    import json

    async for row in export_rows(session, sample=sample):
        yield json.dumps(row, ensure_ascii=False) + "\n"


async def export_csv(session: AsyncSession, *, sample: str | None = None) -> AsyncIterator[str]:
    header = io.StringIO()
    writer = csv.DictWriter(header, fieldnames=_EXPORT_FIELDS)
    writer.writeheader()
    yield header.getvalue()

    async for row in export_rows(session, sample=sample):
        buf = io.StringIO()
        csv.DictWriter(buf, fieldnames=_EXPORT_FIELDS).writerow(row)
        yield buf.getvalue()
