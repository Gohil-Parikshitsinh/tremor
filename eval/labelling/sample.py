"""Builds a stratified labelling sample: `make label-sample NAME=v1 SIZE=400`.

Rumours and tension are rare in real data, so a pure random sample of `SIZE`
items would likely contain too few positives to measure alert precision with
any confidence. This script draws two strata instead:

- **flagged** — the items most likely to be positive. If `enrichments` rows
  exist (Phase B merged), ranks by `inflammatory_score` descending. If not
  (Phase B not merged yet), falls back to a small, documented keyword list of
  panic/call-to-action phrasing (never identity terms — see `_KEYWORDS`
  below and `docs/LABELLING_GUIDE.md`'s ethics rules).
- **random** — a uniform sample over every other item, stratified by
  `(source_type, language)` with a configurable minimum per cell, so no
  language or source type is silently left out of the eval set.

Default split is 60% random / 40% flagged (`--random-frac`), both
configurable. Output is `eval/labelling/samples/<name>.txt`: one
`<item-id> <stratum>` pair per line, preceded by a `#`-prefixed header comment
recording every parameter (including the fixed seed) needed to regenerate the
exact same sample from the same database state.

`eval/labelling/README.md` explains how Phase H must re-weight the two strata
when computing precision/recall from the resulting labels.
"""

from __future__ import annotations

import argparse
import asyncio
import random
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

# Deliberately *not* identity terms (no religion/caste/community/party words —
# see docs/LABELLING_GUIDE.md's ethics rules): panic, urgency and
# call-to-action phrasing drawn from the guide's own rumour/tension examples
# and contracts/src/contracts/fakes/enricher.py's `_INFLAMMATORY_WORDS`/
# `_TOXIC_WORDS`. This is a coarse proxy, not a classifier — it exists only so
# the flagged stratum isn't empty before Phase B ships real `inflammatory_score`s.
DEFAULT_KEYWORDS: tuple[str, ...] = (
    "contaminated",
    "is this true",
    "urgent",
    "don't drink",
    "avoid",
    "mob",
    "boycott",
    "burn",
    "curfew",
    "attack",
    "riot",
    "clash",
    "shoving match",
    "police deployed",
    "spreading",
    "confirm",
    "panic",
    "weapon",
    "revenge",
)

DEFAULT_SEED = 1337
DEFAULT_SIZE = 400
DEFAULT_RANDOM_FRAC = 0.6
DEFAULT_MIN_PER_CELL = 2


@dataclass(frozen=True)
class ItemRecord:
    id: UUID
    source_type: str
    language: str
    text: str
    inflammatory_score: float | None = None


@dataclass(frozen=True)
class SampleRow:
    item_id: UUID
    stratum: str  # "flagged" | "random"


@dataclass
class SampleResult:
    rows: list[SampleRow]
    used_enrichment_scores: bool
    flagged_count: int
    random_count: int
    cell_counts: dict[tuple[str, str], int] = field(default_factory=dict)


def _keyword_score(text: str, keywords: tuple[str, ...]) -> int:
    lowered = text.lower()
    return sum(1 for kw in keywords if kw in lowered)


def build_sample(
    items: list[ItemRecord],
    *,
    size: int,
    seed: int = DEFAULT_SEED,
    random_frac: float = DEFAULT_RANDOM_FRAC,
    min_per_cell: int = DEFAULT_MIN_PER_CELL,
    keywords: tuple[str, ...] = DEFAULT_KEYWORDS,
) -> SampleResult:
    """Pure stratified-sampling core, with no I/O — `main()` wraps this with a
    database fetch and the file write. Deterministic: same `items` (same
    order) + same parameters always produces the same output.
    """
    if size <= 0:
        raise ValueError("size must be positive")
    if not 0.0 <= random_frac <= 1.0:
        raise ValueError("random_frac must be between 0 and 1")

    rng = random.Random(seed)

    # Sort first so "top N by score" ties (and the keyword fallback, which has
    # many ties) break deterministically rather than on dict/DB iteration order.
    items_sorted = sorted(items, key=lambda it: str(it.id))

    used_enrichment_scores = any(it.inflammatory_score is not None for it in items_sorted)
    if used_enrichment_scores:
        scored = [(it, it.inflammatory_score or 0.0) for it in items_sorted]
    else:
        scored = [(it, float(_keyword_score(it.text, keywords))) for it in items_sorted]

    flagged_n = round(size * (1 - random_frac))
    random_n = size - flagged_n

    # Highest score first; stable sort over the id-sorted list keeps ties
    # deterministic without needing a second RNG draw.
    ranked = sorted(scored, key=lambda pair: pair[1], reverse=True)
    flagged_items = [it for it, _score in ranked[:flagged_n]]
    flagged_ids = {it.id for it in flagged_items}

    remaining = [it for it in items_sorted if it.id not in flagged_ids]
    random_items, cell_counts = _stratified_random_sample(
        remaining, n=random_n, min_per_cell=min_per_cell, rng=rng
    )

    rows = [SampleRow(it.id, "flagged") for it in flagged_items]
    rows += [SampleRow(it.id, "random") for it in random_items]
    rng.shuffle(rows)  # interleave so a labelling session isn't all-one-stratum-then-the-other

    return SampleResult(
        rows=rows,
        used_enrichment_scores=used_enrichment_scores,
        flagged_count=len(flagged_items),
        random_count=len(random_items),
        cell_counts=cell_counts,
    )


def _stratified_random_sample(
    items: list[ItemRecord], *, n: int, min_per_cell: int, rng: random.Random
) -> tuple[list[ItemRecord], dict[tuple[str, str], int]]:
    if n <= 0 or not items:
        return [], {}

    cells: dict[tuple[str, str], list[ItemRecord]] = {}
    for it in items:
        cells.setdefault((it.source_type, it.language), []).append(it)

    # Deterministic cell iteration order, independent of dict insertion order.
    cell_keys = sorted(cells)
    for key in cell_keys:
        rng.shuffle(cells[key])  # shuffles in place with the seeded RNG

    n = min(n, len(items))
    chosen: list[ItemRecord] = []
    taken_per_cell: dict[tuple[str, str], int] = dict.fromkeys(cell_keys, 0)

    # Pass 1: guarantee up to `min_per_cell` per non-empty cell (capped by the
    # overall budget `n` and by how many items that cell actually has).
    for key in cell_keys:
        if len(chosen) >= n:
            break
        take = min(min_per_cell, len(cells[key]), n - len(chosen))
        chosen.extend(cells[key][:take])
        taken_per_cell[key] = take

    # Pass 2: fill the rest proportionally to each cell's remaining pool size,
    # round-robin so no single large cell swallows the whole remaining budget.
    remaining_pools = {key: cells[key][taken_per_cell[key] :] for key in cell_keys}
    while len(chosen) < n and any(remaining_pools.values()):
        for key in cell_keys:
            if len(chosen) >= n:
                break
            pool = remaining_pools[key]
            if pool:
                chosen.append(pool.pop(0))
                taken_per_cell[key] += 1

    rng.shuffle(chosen)
    return chosen[:n], taken_per_cell


def _format_header(
    *,
    name: str,
    size: int,
    seed: int,
    random_frac: float,
    min_per_cell: int,
    total_items: int,
    result: SampleResult,
) -> str:
    lines = [
        "# eval/labelling sample — generated by eval/labelling/sample.py",
        f"# name={name} size={size} seed={seed} random_frac={random_frac} "
        f"min_per_cell={min_per_cell}",
        f"# total_items_at_generation_time={total_items}",
        f"# flagged_count={result.flagged_count} random_count={result.random_count}",
        "# flagged_stratum_source="
        + (
            "enrichments.inflammatory_score"
            if result.used_enrichment_scores
            else "keyword_fallback"
        ),
        f"# generated_at={datetime.now(UTC).isoformat()}",
        "# re-run with the exact same name/size/seed/random_frac/min_per_cell against an",
        "# unchanged database to reproduce this file exactly.",
    ]
    return "\n".join(lines) + "\n"


def write_sample_file(
    path: Path,
    *,
    name: str,
    size: int,
    seed: int,
    random_frac: float,
    min_per_cell: int,
    total_items: int,
    result: SampleResult,
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    header = _format_header(
        name=name,
        size=size,
        seed=seed,
        random_frac=random_frac,
        min_per_cell=min_per_cell,
        total_items=total_items,
        result=result,
    )
    body = "\n".join(f"{row.item_id} {row.stratum}" for row in result.rows)
    path.write_text(header + body + ("\n" if body else ""), encoding="utf-8")


async def _fetch_items() -> list[ItemRecord]:
    # Imported lazily so `build_sample`/tests never need the api package or a
    # live database.
    import sqlalchemy as sa
    from api.db.session import get_sessionmaker
    from api.models.enrichment import Enrichment as EnrichmentRow
    from api.models.raw_item import RawItem as RawItemRow
    from api.models.source import Source as SourceRow

    async with get_sessionmaker()() as session:
        stmt = (
            sa.select(
                RawItemRow.id,
                SourceRow.type,
                RawItemRow.language,
                RawItemRow.text,
                EnrichmentRow.inflammatory_score,
            )
            .join(SourceRow, SourceRow.id == RawItemRow.source_id)
            .outerjoin(EnrichmentRow, EnrichmentRow.item_id == RawItemRow.id)
        )
        rows = (await session.execute(stmt)).all()

    return [
        ItemRecord(
            id=row.id,
            source_type=row.type,
            language=row.language,
            text=row.text,
            inflammatory_score=row.inflammatory_score,
        )
        for row in rows
    ]


async def main_async(args: argparse.Namespace) -> None:
    items = await _fetch_items()
    result = build_sample(
        items,
        size=args.size,
        seed=args.seed,
        random_frac=args.random_frac,
        min_per_cell=args.min_per_cell,
    )
    out_path = Path(args.samples_dir) / f"{args.name}.txt"
    write_sample_file(
        out_path,
        name=args.name,
        size=args.size,
        seed=args.seed,
        random_frac=args.random_frac,
        min_per_cell=args.min_per_cell,
        total_items=len(items),
        result=result,
    )
    print(
        f"wrote {out_path} ({len(result.rows)} rows: "
        f"{result.flagged_count} flagged, {result.random_count} random; "
        f"flagged source: "
        f"{'enrichments' if result.used_enrichment_scores else 'keyword fallback'})"
    )


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--name", required=True, help="sample file name, e.g. v1")
    parser.add_argument("--size", type=int, default=DEFAULT_SIZE)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--random-frac", type=float, default=DEFAULT_RANDOM_FRAC)
    parser.add_argument("--min-per-cell", type=int, default=DEFAULT_MIN_PER_CELL)
    parser.add_argument("--samples-dir", default="eval/labelling/samples")
    return parser


def main() -> None:
    args = build_arg_parser().parse_args()
    asyncio.run(main_async(args))


if __name__ == "__main__":
    main()
