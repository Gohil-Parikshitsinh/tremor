# Phase B: Enrichment

Real `Enricher`, `Geocoder`, `Embedder` and scoring, living in their own uv
workspace package (`enrichment/`) so `api` stays free of heavy ML
dependencies (torch, transformers, sentence-transformers). `worker/src/worker/tasks/enrich.py`
is the only place that wires this package into the Celery app.

**Out of scope here, deferred to Phase E:** `StoryDetector` and
`SignalDetector`. `docs/ARCHITECTURE.md` lists them under "Phase B", but the
Wave 1 brief scoped this phase to `Enricher`/`Geocoder`/`Embedder` and scoring
only; story clustering and signal thresholds need real embeddings landed in
`enrichments` first, which is what this phase produces.

## Models and why

| Component | Model | Why |
|---|---|---|
| Embedder | `BAAI/bge-m3` (via `sentence-transformers`, CPU) | Dense output is exactly `contracts.models.EMBEDDING_DIM` (1024) with no projection needed; trained for retrieval across 100+ languages including Hindi, Gujarati and code-mixed text; runs on CPU in reasonable time (see below). |
| Toxicity | `textdetox/xlmr-large-toxicity-classifier` (XLM-RoBERTa-large, binary toxic/neutral) | Its model card explicitly lists Hindi (`hi`) among its 9 covered languages (en, ru, uk, de, es, am, ar, zh, hi) — see PB-002. |
| Geocoder | Gazetteer-backed (`fixtures/gazetteer_gujarat.csv` via the real `gazetteer` table) | No external geocoding API allowed by the brief; exact + `pg_trgm` fuzzy matching is enough for a ~53-row gazetteer. |
| Entities | Rule-based (places from the Geocoder + regex/keyword organisation/event detection + a Title-Case heuristic for person names) | No third CPU-heavy model added on top of the embedder and toxicity classifier; documented gaps below. |

`EMBEDDER` (`fake` default | `bge-m3`) and `TOXICITY_CLASSIFIER` (`fake`
default | `real`) switch between `contracts.fakes.FakeEmbedder` /
`enrichment.toxicity.FakeToxicityClassifier` and the real models — see
`.env.example`. **Tests and CI always run with both set to `fake`** (the
default), so `make test` never downloads a model. `enrichment/tests/test_embedder.py`
and `test_toxicity.py` contain real-model tests gated behind
`TREMOR_RUN_REAL_MODEL_TESTS=1`.

Both real models are lazily loaded exactly once per process (first call),
then reused — see `enrichment/src/enrichment/embedder.py`'s `_ensure_loaded`
and `toxicity.py`'s equivalent. `RealEmbedder.embed_batch` is the fast path
(one forward pass for the whole batch); `worker.tasks.enrich_backfill`
enriches item-by-item today (simplicity over throughput — see "Known gaps"),
but the `Embedder`/`ToxicityClassifier` interfaces both expose a batch method
for a later optimisation.

## CPU cost (measured)

Measured on this container (4 vCPU, no GPU), after the model is already
loaded into the process (first call always pays a one-time load cost on top
of this):

| Model | Per-item cost |
|---|---|
| Toxicity (`textdetox/xlmr-large-toxicity-classifier`) | ~13 ms/item (batch of 10, single-sentence inputs) |
| Embedder (`BAAI/bge-m3`) | ~34 ms/item batched (batch of 20), ~126 ms/item one-at-a-time (per-call forward-pass overhead not amortised — `RealEnricher.enrich()` and today's one-item-at-a-time `enrich_backfill` pay this higher cost; see "Known gaps") |
| Fake embedder + fake toxicity + lexicon scoring + gazetteer geocoding | ~2.7 ms/item mean (`eval/enrichment/report.md`, 200-item fixture) |

`eval/enrichment/report.md`'s "CPU cost" section has the end-to-end
`RealEnricher.enrich()` figure for whichever `EMBEDDER`/`TOXICITY_CLASSIFIER`
the report was generated with.

## Languages covered

- **Geocoder**: English, Hindi (Devanagari) and Gujarati script, plus common
  romanisations/aliases from `fixtures/gazetteer_gujarat.csv`'s `aliases`
  column (e.g. "Baroda" -> Vadodara, "Amdavad" -> Ahmedabad). Devanagari and
  Gujarati postpositions routinely attach to the place name with no space
  (e.g. Gujarati "વડોદરામાં" = "વડોદરા" + "માં"); `find_exact_matches` uses a
  plain substring match for non-ASCII names instead of a word-boundary regex
  for exactly this reason (Latin names keep the boundary, so "Anand" doesn't
  match inside "Anandpur").
- **Toxicity**: English, Hindi explicitly (model card); Gujarati is **not**
  listed on the model card (PB-002) — still scored because XLM-RoBERTa's
  pretraining corpus includes Gujarati and code-mixed text, but without a
  dedicated fine-tuning signal for it. Hinglish (code-mixed) is likewise
  scored without dedicated fine-tuning.
- **Inflammatory lexicon**: hand-written phrases in English, Hindi
  (Devanagari), Gujarati and common Hinglish/romanised forms
  (`enrichment/src/enrichment/scoring.py`).
- **Embedder**: `bge-m3` is trained across 100+ languages, Hindi, Gujarati
  and code-mixed text included.
- **Entities**: places cover all three scripts (via the Geocoder); the
  person-name heuristic is Latin-script/Title-Case only (see gap below).

## Known gaps

- **Entity extraction has no NER model.** Organisation/event detection is a
  fixed keyword/regex list (English-centric, plus a small Hindi/Gujarati
  keyword set); person-name detection only catches Title-Case Latin-script
  two-word sequences, so it misses most Hindi/Gujarati-script person names
  and single-word names entirely. A real multilingual NER model would close
  this, at the cost of a third CPU model in the enrichment path — left as a
  documented limitation rather than added speculatively.
- **Toxicity classifier doesn't explicitly cover Gujarati** (PB-002).
- **Geocoder is gazetteer-only** (53 rows: 33 districts, ~18 towns/areas, 1
  state, 1 area) — anything outside `fixtures/gazetteer_gujarat.csv` (e.g. a
  neighbourhood not listed, or a place outside Gujarat) is never returned,
  by design (no external geocoding API), but also never geocoded even if a
  human would recognise it.
- **Ambiguous names with no disambiguating district in the text** fall back
  to an arbitrary-but-deterministic pick (lowest gazetteer id) at reduced
  confidence (0.5) — see `enrichment/src/enrichment/geocoder.py::disambiguate`
  and the "Veraval" case documented in `eval/enrichment/report.md`.
- **`enrich_backfill` processes items one at a time**, not via
  `Embedder.embed_batch`'s batched fast path — simpler and still fast enough
  for the fixture-sized backfill exercised here (see CPU cost above), but a
  real-scale backfill would be meaningfully faster batched. Left for whoever
  tunes worker throughput next, since it's a non-breaking internal change.
- **Celery tasks create a fresh DB engine per invocation** rather than
  reusing a cached one (see `enrichment/src/enrichment/db.py::create_scoped_sessionmaker`'s
  docstring) — necessary because each task runs its own `asyncio.run()` (a
  fresh event loop every time), and asyncpg connection pools are bound to the
  loop that first used them. This trades a small per-task connection-setup
  cost for correctness; `enrich_backfill` still shares one engine across its
  whole batch run.

## How to switch models

Set in `.env` (or the environment) — see `.env.example`:

```
EMBEDDER=bge-m3                      # or "fake" (default, tests/CI)
EMBEDDER_MODEL_NAME=BAAI/bge-m3       # any sentence-transformers model producing EMBEDDING_DIM dims
TOXICITY_CLASSIFIER=real             # or "fake" (default, tests/CI)
TOXICITY_MODEL_NAME=textdetox/xlmr-large-toxicity-classifier  # any transformers text-classification model with a "toxic" label
GEOCODER_TRIGRAM_THRESHOLD=0.45       # pg_trgm similarity cutoff for fuzzy place matches
```

`RealEmbedder._embed_batch_sync` raises `ValueError` if a swapped-in model's
output dimension doesn't equal `contracts.models.EMBEDDING_DIM` — change the
model and the dimension together (see `docs/DECISIONS.md` P0-011) or not at
all.

## Evaluation

`make eval-enrichment` (or `EMBEDDER=bge-m3 TOXICITY_CLASSIFIER=real make
eval-enrichment` for the real-model numbers) runs
`eval/enrichment/run_eval.py` against the seeded database and
`fixtures/synthetic_items.jsonl`, and writes `eval/enrichment/report.md`.
