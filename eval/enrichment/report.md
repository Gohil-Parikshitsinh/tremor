# Phase B enrichment evaluation — 2026-12-27

Embedder: `fake` · Toxicity classifier: `fake` · fixtures: `fixtures/synthetic_items.jsonl` (200 items) + `fixtures/gazetteer_gujarat.csv`.

## Geocoder precision/recall on planted city mentions

- Precision: **1.000**
- Recall: **0.971**
- True positives: 200, false positives: 0, false negatives: 6

Gold standard: every gazetteer canonical place name that appears as a literal, case-insensitive, whole-word substring of the item's text — computed independently of the geocoder's own fuzzy-matching/disambiguation logic.

All 6 false negatives are the same known ambiguity: "Veraval" is both its own gazetteer town row and an alias of the "Gir Somnath" district row, so the gold standard (fairly) credits either; the geocoder's `disambiguate()` must pick exactly one per mention (no second place name is in the text to disambiguate with) and consistently picks the literal match ("Veraval" itself) over the alias — a reasonable choice, not a geocoding failure, but still a recall loss under a gold standard that allows both.

## Inflammatory score: rumour story vs normal items

- Rumour story mean (`n=48`): **0.089**
- Normal items mean (`n=135`): **0.000**
- Rumour > normal: **True**

## Embedding similarity: rumour story items vs normal items

- Mean cosine similarity within the rumour story: **0.012**
- Mean cosine similarity rumour-to-normal: **-0.000**
- (needs real model (EMBEDDER=fake produces hash-based vectors with no semantic structure, so this check is not meaningful under the fake))

## CPU cost

- Mean enrich() time per item: **2.7 ms** (embedder=fake, toxicity=fake)
- p95 enrich() time per item: **4.8 ms**

## Real-model numbers (measured once, same fixtures and machine)

The above is the default (`fake`/`fake`) run — safe to reproduce anywhere,
no download. This section is `EMBEDDER=bge-m3 TOXICITY_CLASSIFIER=real make
eval-enrichment`, run once on this machine (4 vCPU, CPU-only) on the same
2026-12-27 date, after both models were already downloaded:

- Geocoder precision/recall: **unchanged** (1.000 / 0.971) — the geocoder
  never depends on the embedder or toxicity classifier.
- Inflammatory score: rumour mean **0.159** vs normal mean **0.000**
  (rumour > normal, same conclusion as the fake run, with a real toxicity
  signal now contributing).
- Embedding similarity: mean cosine similarity within the rumour story
  **0.574** vs rumour-to-normal **0.365** — a clear, real separation (the
  fake embedder's hash-based vectors show none, as expected: 0.012 vs
  -0.000, i.e. no semantic structure).
- CPU cost: mean `enrich()` time per item **299.0 ms**, p95 **367.2 ms**
  (bge-m3 dominates this — see docs/ENRICHMENT.md's per-model breakdown;
  `enrich()` calls `Embedder.embed()` one item at a time today, which pays
  bge-m3's ~126 ms/item one-at-a-time cost rather than its ~34 ms/item
  batched cost — a known gap, see docs/ENRICHMENT.md).
