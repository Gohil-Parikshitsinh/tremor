"""Inter-rater agreement between two labellers: `make label-agreement SAMPLE=v1
A=alice B=bob` (`A`/`B` optional — see `_pick_best_pair`).

Computes raw (percent) agreement and Cohen's kappa over every item both
labellers labelled, overall and broken out per `language`, plus the list of
items they disagreed on (for a human to go discuss, per
`eval/labelling/README.md`'s second-labeller-pass workflow).
"""

from __future__ import annotations

import argparse
import asyncio
import math
from collections import Counter
from dataclasses import dataclass, field


@dataclass(frozen=True)
class LabelPair:
    item_id: str
    language: str
    label_a: str
    label_b: str


@dataclass(frozen=True)
class AgreementStats:
    n: int
    raw_agreement: float
    kappa: float


@dataclass(frozen=True)
class AgreementReport:
    overall: AgreementStats
    by_language: dict[str, AgreementStats]
    disagreements: list[LabelPair] = field(default_factory=list)


def raw_agreement(pairs: list[tuple[str, str]]) -> float:
    if not pairs:
        return math.nan
    agree = sum(1 for a, b in pairs if a == b)
    return agree / len(pairs)


def cohens_kappa(pairs: list[tuple[str, str]]) -> float:
    """Cohen's kappa for two raters over the same `n` items.

    `po` is the raw observed agreement rate; `pe` is the agreement rate
    expected by chance alone, given each rater's own marginal label
    distribution: `pe = sum_k( P(rater_a=k) * P(rater_b=k) )`.
    `kappa = (po - pe) / (1 - pe)`.

    Edge case: if `pe == 1` (both raters always gave the exact same single
    label, so there's no variation to explain), the denominator is zero.
    By convention this is reported as `1.0` (since `po` must also be `1` in
    that case — total, trivial agreement) rather than raising or returning
    `nan`, which would be misleading for a report meant to flag `kappa` as
    "good"/"poor".
    """
    if not pairs:
        return math.nan

    n = len(pairs)
    po = raw_agreement(pairs)

    labels_a = Counter(a for a, _b in pairs)
    labels_b = Counter(b for _a, b in pairs)
    all_labels = set(labels_a) | set(labels_b)
    pe = sum((labels_a.get(k, 0) / n) * (labels_b.get(k, 0) / n) for k in all_labels)

    if math.isclose(pe, 1.0):
        return 1.0
    return (po - pe) / (1 - pe)


def compute_agreement(pairs: list[LabelPair]) -> AgreementReport:
    overall_pairs = [(p.label_a, p.label_b) for p in pairs]
    overall = AgreementStats(
        n=len(pairs), raw_agreement=raw_agreement(overall_pairs), kappa=cohens_kappa(overall_pairs)
    )

    by_language: dict[str, AgreementStats] = {}
    languages = sorted({p.language for p in pairs})
    for lang in languages:
        lang_pairs = [(p.label_a, p.label_b) for p in pairs if p.language == lang]
        by_language[lang] = AgreementStats(
            n=len(lang_pairs),
            raw_agreement=raw_agreement(lang_pairs),
            kappa=cohens_kappa(lang_pairs),
        )

    disagreements = [p for p in pairs if p.label_a != p.label_b]
    return AgreementReport(overall=overall, by_language=by_language, disagreements=disagreements)


async def _fetch_label_pairs(
    *, sample: str | None, labeller_a: str | None, labeller_b: str | None
) -> tuple[list[LabelPair], str, str]:
    # Imported lazily so `compute_agreement`/the unit tests never need the api
    # package or a live database.
    import sqlalchemy as sa
    from api.db.session import get_sessionmaker
    from api.models.label import Label as LabelRow
    from api.models.raw_item import RawItem as RawItemRow

    item_ids: set[str] | None = None
    if sample is not None:
        item_ids = {item_id for item_id, _stratum in _read_sample(sample)}

    async with get_sessionmaker()() as session:
        filters = []
        if item_ids is not None:
            filters.append(sa.cast(LabelRow.item_id, sa.String).in_(item_ids))
        stmt = (
            sa.select(LabelRow.item_id, LabelRow.labeller, LabelRow.label, RawItemRow.language)
            .join(RawItemRow, RawItemRow.id == LabelRow.item_id)
            .where(*filters)
        )
        rows = (await session.execute(stmt)).all()

    by_item: dict[str, dict[str, str]] = {}
    language_by_item: dict[str, str] = {}
    for row in rows:
        item_key = str(row.item_id)
        by_item.setdefault(item_key, {})[row.labeller] = row.label
        language_by_item[item_key] = row.language

    if labeller_a is None or labeller_b is None:
        labeller_a, labeller_b = _pick_best_pair(by_item)

    pairs = [
        LabelPair(
            item_id=item_id,
            language=language_by_item[item_id],
            label_a=labels[labeller_a],
            label_b=labels[labeller_b],
        )
        for item_id, labels in by_item.items()
        if labeller_a in labels and labeller_b in labels
    ]
    return pairs, labeller_a, labeller_b


def _pick_best_pair(by_item: dict[str, dict[str, str]]) -> tuple[str, str]:
    """When `A`/`B` aren't given, pick the pair of labellers with the most
    items labelled in common (ties broken alphabetically, for determinism).
    """
    overlap: Counter[tuple[str, str]] = Counter()
    for labels in by_item.values():
        labellers = sorted(labels)
        for i, a in enumerate(labellers):
            for b in labellers[i + 1 :]:
                overlap[(a, b)] += 1
    if not overlap:
        raise ValueError("no two labellers have labelled any item in common")
    return max(overlap.items(), key=lambda kv: (kv[1], tuple(reversed(kv[0]))))[0]


def _read_sample(name: str) -> list[tuple[str, str]]:
    import sys
    from pathlib import Path

    # Reuse the exact same tiny parser api/src/api/services/labels.py uses,
    # duplicated rather than imported: `eval/` isn't a dependency of `api`
    # (and shouldn't become one), and the format is a two-column text file,
    # not worth a shared module for.
    path = Path("eval/labelling/samples") / f"{name}.txt"
    rows: list[tuple[str, str]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if len(parts) == 2:
            rows.append((parts[0], parts[1]))
    print(f"(sample filter: {len(rows)} items from {path})", file=sys.stderr)
    return rows


def _print_report(report: AgreementReport, *, labeller_a: str, labeller_b: str) -> None:
    print(f"agreement between {labeller_a!r} and {labeller_b!r} ({report.overall.n} shared items)")
    print(f"  overall: raw={report.overall.raw_agreement:.3f} kappa={report.overall.kappa:.3f}")
    for lang, stats in sorted(report.by_language.items()):
        print(f"  {lang}: n={stats.n} raw={stats.raw_agreement:.3f} kappa={stats.kappa:.3f}")
    if report.disagreements:
        print(f"  {len(report.disagreements)} disagreements:")
        for d in report.disagreements:
            print(f"    item={d.item_id} lang={d.language} a={d.label_a!r} b={d.label_b!r}")


async def main_async(args: argparse.Namespace) -> None:
    pairs, labeller_a, labeller_b = await _fetch_label_pairs(
        sample=args.sample, labeller_a=args.a, labeller_b=args.b
    )
    if not pairs:
        print("no items have been labelled by both labellers yet")
        return
    report = compute_agreement(pairs)
    _print_report(report, labeller_a=labeller_a, labeller_b=labeller_b)


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sample", default=None, help="restrict to this sample's items")
    parser.add_argument("--a", default=None, help="first labeller name")
    parser.add_argument("--b", default=None, help="second labeller name")
    return parser


def main() -> None:
    args = build_arg_parser().parse_args()
    asyncio.run(main_async(args))


if __name__ == "__main__":
    main()
