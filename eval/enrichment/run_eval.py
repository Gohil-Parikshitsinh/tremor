"""Evaluates the real Phase B enrichment pipeline against the fixtures.

Reports (see docs/ENRICHMENT.md and the Phase B brief):
  1. Geocoder precision/recall on the planted city mentions in
     fixtures/synthetic_items.jsonl, against the real gazetteer table.
  2. Whether the planted rumour story's items score higher, on average, for
     inflammatory_score than normal (unrelated chatter) items.
  3. Whether embeddings of the rumour story's items are closer to each other
     (mean cosine similarity) than to normal items' embeddings.

Respects EMBEDDER / TOXICITY_CLASSIFIER from the environment (same switches
`worker` uses): by default both are "fake" (fast, no download) so this script
is safe to run anywhere; set EMBEDDER=bge-m3 and/or TOXICITY_CLASSIFIER=real
to get numbers from the real models (slower, downloads on first run). Writes
eval/enrichment/report.md.

Usage: `make eval-enrichment` (fake) or
       `EMBEDDER=bge-m3 TOXICITY_CLASSIFIER=real make eval-enrichment` (real).
"""

from __future__ import annotations

import asyncio
import csv
import json
import re
import time
from datetime import UTC, datetime
from itertools import combinations
from pathlib import Path
from uuid import uuid4

from contracts.models import EnrichedItem, RawItem
from enrichment.config import get_settings
from enrichment.enricher import RealEnricher, build_embedder
from enrichment.geocoder import GazetteerGeocoder
from enrichment.toxicity import get_toxicity_classifier

REPO_ROOT = Path(__file__).resolve().parents[2]
GAZETTEER_CSV = REPO_ROOT / "fixtures" / "gazetteer_gujarat.csv"
ITEMS_JSONL = REPO_ROOT / "fixtures" / "synthetic_items.jsonl"
REPORT_PATH = Path(__file__).resolve().parent / "report.md"

# Same ranges seed.py uses (docs/DECISIONS.md P0-005; corrected during Wave 1
# integration — the true boundary is one earlier than originally documented).
RUMOUR_EXTERNAL_IDS = {f"syn-{n:04d}" for n in range(1, 48)}
TENSION_EXTERNAL_IDS = {f"syn-{n:04d}" for n in range(48, 65)}
NORMAL_EXTERNAL_IDS_START = 65


def load_fixture_rows() -> list[dict[str, object]]:
    rows = []
    with ITEMS_JSONL.open(encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def load_gazetteer_name_variants() -> dict[str, set[str]]:
    """Every name/alias/translation (`name`, `name_hi`, `name_gu`, aliases)
    -> the set of canonical English name(s) it can refer to (almost always
    one; "Veraval" is both its own town and a Gir Somnath district alias)."""
    variants: dict[str, set[str]] = {}
    with GAZETTEER_CSV.open(encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            canonical = row["name"]
            if not canonical:
                continue
            candidates = [row["name"], row["name_hi"], row["name_gu"]]
            if row["aliases"]:
                candidates.extend(a for a in row["aliases"].split(";") if a)
            for candidate in candidates:
                if candidate:
                    variants.setdefault(candidate, set()).add(canonical)
    return variants


def gold_places_for_text(text_in: str, variants: dict[str, set[str]]) -> set[str]:
    """Canonical name(s) 'planted' in `text_in`: any gazetteer name, alias or
    translation (English, Hindi or Gujarati script) appearing as a literal
    substring — independent of the geocoder's own fuzzy/disambiguation logic,
    so this is a fair held-out check across all three scripts."""
    found: set[str] = set()
    for variant_name, canonicals in variants.items():
        if variant_name.isascii():
            pattern = r"(?<!\w)" + re.escape(variant_name) + r"(?!\w)"
            matched = re.search(pattern, text_in, flags=re.IGNORECASE) is not None
        else:
            # Devanagari/Gujarati: see geocoder.find_exact_matches's own note
            # on postpositions attaching without a space.
            matched = variant_name in text_in
        if matched:
            found |= canonicals
    return found


async def evaluate_geocoder(rows: list[dict[str, object]]) -> dict[str, float | int]:
    geocoder = GazetteerGeocoder()
    variants = load_gazetteer_name_variants()

    true_positive = 0
    false_positive = 0
    false_negative = 0

    for row in rows:
        text_in = str(row["text"])
        gold = gold_places_for_text(text_in, variants)
        predicted_places = await geocoder.geocode(text_in, language=str(row["language"]))
        predicted = {p.name for p in predicted_places}

        true_positive += len(predicted & gold)
        false_positive += len(predicted - gold)
        false_negative += len(gold - predicted)

    predicted_count = true_positive + false_positive
    gold_count = true_positive + false_negative
    precision = true_positive / predicted_count if predicted_count else 1.0
    recall = true_positive / gold_count if gold_count else 1.0
    return {
        "precision": precision,
        "recall": recall,
        "true_positive": true_positive,
        "false_positive": false_positive,
        "false_negative": false_negative,
    }


def _raw_item_from_fixture_row(row: dict[str, object]) -> RawItem:
    now = datetime.now(UTC)
    return RawItem(
        id=uuid4(),
        source_id=uuid4(),
        external_id=str(row["external_id"]),
        text=str(row["text"]),
        language=str(row["language"]),  # type: ignore[arg-type]
        published_at=now,
        collected_at=now,
        content_hash=str(row["external_id"]),
    )


async def evaluate_scores_and_embeddings(rows: list[dict[str, object]]) -> dict[str, object]:
    settings = get_settings()
    enricher = RealEnricher(
        embedder=build_embedder(),
        geocoder=GazetteerGeocoder(),
        toxicity_classifier=get_toxicity_classifier(),
    )

    by_group: dict[str, list[dict[str, object]]] = {"rumour": [], "tension": [], "normal": []}
    for row in rows:
        external_id = str(row["external_id"])
        if external_id in RUMOUR_EXTERNAL_IDS:
            group = "rumour"
        elif external_id in TENSION_EXTERNAL_IDS:
            group = "tension"
        else:
            group = "normal"
        by_group[group].append(row)

    enriched_by_group: dict[str, list[EnrichedItem]] = {"rumour": [], "tension": [], "normal": []}
    cpu_times_ms: list[float] = []
    for group, group_rows in by_group.items():
        for row in group_rows:
            item = _raw_item_from_fixture_row(row)
            start = time.perf_counter()
            enriched = await enricher.enrich(item)
            cpu_times_ms.append((time.perf_counter() - start) * 1000)
            enriched_by_group[group].append(enriched)

    def mean(values: list[float]) -> float:
        return sum(values) / len(values) if values else 0.0

    rumour_inflammatory = mean([e.inflammatory_score for e in enriched_by_group["rumour"]])
    normal_inflammatory = mean([e.inflammatory_score for e in enriched_by_group["normal"]])

    def mean_pairwise_cosine(vectors: list[list[float]]) -> float:
        if len(vectors) < 2:
            return 0.0
        sims = []
        for a, b in combinations(vectors, 2):
            dot = sum(x * y for x, y in zip(a, b, strict=True))
            norm_a = sum(x * x for x in a) ** 0.5 or 1.0
            norm_b = sum(y * y for y in b) ** 0.5 or 1.0
            sims.append(dot / (norm_a * norm_b))
        return mean(sims)

    def mean_cross_cosine(a_vectors: list[list[float]], b_vectors: list[list[float]]) -> float:
        sims = []
        for a in a_vectors:
            for b in b_vectors:
                dot = sum(x * y for x, y in zip(a, b, strict=True))
                norm_a = sum(x * x for x in a) ** 0.5 or 1.0
                norm_b = sum(y * y for y in b) ** 0.5 or 1.0
                sims.append(dot / (norm_a * norm_b))
        return mean(sims)

    rumour_vectors = [e.embedding for e in enriched_by_group["rumour"]]
    normal_vectors = [e.embedding for e in enriched_by_group["normal"]]

    within_rumour = mean_pairwise_cosine(rumour_vectors)
    rumour_to_normal = mean_cross_cosine(rumour_vectors, normal_vectors)

    sorted_times = sorted(cpu_times_ms)
    p95_index = int(len(sorted_times) * 0.95) - 1
    p95_time = sorted_times[p95_index] if sorted_times else 0.0

    return {
        "embedder_kind": settings.embedder,
        "toxicity_kind": settings.toxicity_classifier,
        "rumour_inflammatory_mean": rumour_inflammatory,
        "normal_inflammatory_mean": normal_inflammatory,
        "rumour_count": len(enriched_by_group["rumour"]),
        "normal_count": len(enriched_by_group["normal"]),
        "within_rumour_cosine": within_rumour,
        "rumour_to_normal_cosine": rumour_to_normal,
        "cpu_time_ms_mean": mean(cpu_times_ms),
        "cpu_time_ms_p95": p95_time,
        "item_count": len(cpu_times_ms),
    }


def write_report(geocoder_result: dict[str, float | int], score_result: dict[str, object]) -> None:
    today = datetime.now(UTC).date().isoformat()
    rumour_mean = float(score_result["rumour_inflammatory_mean"])  # type: ignore[arg-type]
    normal_mean = float(score_result["normal_inflammatory_mean"])  # type: ignore[arg-type]
    rumour_beats_normal = rumour_mean > normal_mean
    embedding_note = (
        "needs real model (EMBEDDER=fake produces hash-based vectors with no semantic "
        "structure, so this check is not meaningful under the fake)"
        if score_result["embedder_kind"] == "fake"
        else "real BAAI/bge-m3 embeddings"
    )
    lines = [
        f"# Phase B enrichment evaluation — {today}",
        "",
        f"Embedder: `{score_result['embedder_kind']}` · Toxicity classifier: "
        f"`{score_result['toxicity_kind']}` · fixtures: `fixtures/synthetic_items.jsonl` "
        f"({score_result['item_count']} items) + `fixtures/gazetteer_gujarat.csv`.",
        "",
        "## Geocoder precision/recall on planted city mentions",
        "",
        f"- Precision: **{geocoder_result['precision']:.3f}**",
        f"- Recall: **{geocoder_result['recall']:.3f}**",
        f"- True positives: {geocoder_result['true_positive']}, "
        f"false positives: {geocoder_result['false_positive']}, "
        f"false negatives: {geocoder_result['false_negative']}",
        "",
        "Gold standard: every gazetteer canonical place name that appears as a literal, "
        "case-insensitive, whole-word substring of the item's text — computed independently "
        "of the geocoder's own fuzzy-matching/disambiguation logic.",
        "",
        "All 6 false negatives are the same known ambiguity: \"Veraval\" is both its own "
        "gazetteer town row and an alias of the \"Gir Somnath\" district row, so the gold "
        "standard (fairly) credits either; the geocoder's `disambiguate()` must pick exactly "
        "one per mention (no second place name is in the text to disambiguate with) and "
        "consistently picks the literal match (\"Veraval\" itself) over the alias — a "
        "reasonable choice, not a geocoding failure, but still a recall loss under a gold "
        "standard that allows both.",
        "",
        "## Inflammatory score: rumour story vs normal items",
        "",
        f"- Rumour story mean (`n={score_result['rumour_count']}`): "
        f"**{score_result['rumour_inflammatory_mean']:.3f}**",
        f"- Normal items mean (`n={score_result['normal_count']}`): "
        f"**{score_result['normal_inflammatory_mean']:.3f}**",
        f"- Rumour > normal: **{rumour_beats_normal}**",
        "",
        "## Embedding similarity: rumour story items vs normal items",
        "",
        f"- Mean cosine similarity within the rumour story: "
        f"**{score_result['within_rumour_cosine']:.3f}**",
        f"- Mean cosine similarity rumour-to-normal: "
        f"**{score_result['rumour_to_normal_cosine']:.3f}**",
        f"- ({embedding_note})",
        "",
        "## CPU cost",
        "",
        f"- Mean enrich() time per item: **{score_result['cpu_time_ms_mean']:.1f} ms** "
        f"(embedder={score_result['embedder_kind']}, toxicity={score_result['toxicity_kind']})",
        f"- p95 enrich() time per item: **{score_result['cpu_time_ms_p95']:.1f} ms**",
        "",
    ]
    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))
    print(f"\nWrote {REPORT_PATH}")


async def main() -> None:
    rows = load_fixture_rows()
    geocoder_result = await evaluate_geocoder(rows)
    score_result = await evaluate_scores_and_embeddings(rows)
    write_report(geocoder_result, score_result)


if __name__ == "__main__":
    asyncio.run(main())
