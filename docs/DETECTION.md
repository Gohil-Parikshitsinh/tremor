# Story and signal detection (Phase E)

Real implementations of `contracts.interfaces.StoryDetector`/`SignalDetector`,
replacing Wave 1's hand-planted `stories`/`signals`/`alerts` fixtures with
genuine clustering and windowed signal detection. Code lives in the
`detection/` uv workspace package (`detection/src/detection/`); the Celery
tasks that run it against Postgres/Redis live in
`worker/src/worker/tasks/stories.py`.

## Event time, not wall-clock time

Every window, rate and "last seen" calculation uses the item's own
`published_at` — never `datetime.now()`. Replaying the 48 hours of
`fixtures/synthetic_items.jsonl` in a few seconds (as `eval/stories/run_eval.py`
does) produces the same stories and signals as if they had arrived live,
because nothing in `detection/` reads the wall clock.

One deliberate exception: the periodic **beat** sweeps
(`worker.tasks.detect_signals_all`, `worker.tasks.merge_stories`) decide
*which stories to look at right now* using the real current time
(`datetime.now(UTC)`) — that's a scheduling decision about when the sweep
itself runs, not a detection-logic window calculation, and it never flows
into `EmbeddingStoryDetector`/`WindowSignalDetector`, which only ever see the
event times the task layer passes them.

### Protocol extension for event time and raw text

`contracts.models.EnrichedItem` (frozen) carries neither a timestamp nor the
item's raw text, but story/signal detection needs both. Rather than request
a contract change, `EmbeddingStoryDetector.assign`/`WindowSignalDetector.detect`
keep the exact Protocol signature (`item, candidate_stories` / `story, items`)
and add **keyword-only, defaulted** parameters for everything else
(`raw_item`/`now` and `published_at`/`now`/`district_baseline_rate`/
`older_stories`, respectively). Omitting them raises `ValueError` rather than
silently falling back to wall-clock time. See `docs/DECISIONS.md` PE-002.

## Story detection (`detection.stories.EmbeddingStoryDetector`)

1. **Candidate retrieval** (done by the task, not the detector): stories
   whose `last_seen` is within `STORY_ACTIVE_HOURS` (default 72h) of the
   item's `published_at`, nearest by cosine distance on `stories.centroid`
   (pgvector HNSW index, `vector_cosine_ops`), top `STORY_CANDIDATES`
   (default 10).
2. **Assignment**: join the best-scoring candidate if
   `cosine_similarity + (STORY_DISTRICT_BOOST if same district else 0) >= STORY_JOIN_THRESHOLD`;
   otherwise start a new story. The district boost only ever changes *which*
   candidate wins or whether the floor is crossed — it never discounts a
   genuinely better embedding match in favour of a worse one in the right
   district (it's additive, not a multiplier or override).
3. **Centroid update on join**: normalized running mean of member embeddings
   (`detection._math.running_mean` + `normalize`), weighted by the story's
   `item_count` so far — this is exact (every member always has an
   embedding).
4. **Area update on join**: running mean of member `(lon, lat)`, ignoring
   items with no location. **Known limitation**: this is *approximated*
   using `item_count` as the averaging weight, not a separate "how many
   members had a location" counter, because `Story` (frozen) has no such
   field. Accurate when most members are geocoded; skews when a story
   accumulates many ungeocoded members before a geocoded one arrives. See
   `docs/DECISIONS.md` PE-003.
5. **Title/summary, no LLM**: a brand-new story's title/summary come from its
   one item's first sentence. As a story grows, `detection.stories.
   recompute_title_summary` is called by the task every `STORY_TITLE_
   RECOMPUTE_STEP`-th member (default every 5th), not on every item: title =
   the most-central member's (highest cosine similarity to the current
   centroid) first sentence, trimmed to `STORY_TITLE_MAX_CHARS` (120);
   summary = up to `STORY_SUMMARY_MAX_SENTENCES` (3) most-central *distinct*
   sentences, most-central member first. Sentences are used verbatim, in
   their original language/script (`detection.text`'s punctuation-based
   splitter handles `.`, `!`, `?`, and the Devanagari/Gujarati danda `।`/`॥`)
   — no translation, no transliteration.

### Thresholds and calibration

Defaults (`detection.config.Settings`) were calibrated by hand against only
the **first 24 hours** of `fixtures/synthetic_items.jsonl`, using the real
`bge-m3` embedder, and never tuned against the full 48h or the held-out
second 24h reported in `eval/stories/report.md` (see `docs/DECISIONS.md`
PE-001 for the exact numbers and reasoning). Headline finding: a single
global cosine-similarity floor **cannot perfectly separate** "the same
planted story, paraphrased across four languages/scripts" from "an unrelated
item that happens to share some vocabulary" in this fixture — the chosen
`STORY_JOIN_THRESHOLD=0.60` trades some clustering precision (a few
unrelated items can cross the floor and over-merge) for recall on the
stories that matter (both planted stories now land ≥85% in one model story
and get real signals; see the report for the exact precision numbers). This
is a genuine, measured limitation of nearest-centroid clustering on 1024-dim
dense embeddings with a static threshold, not a bug to "fix" by further
tuning on the same 200 posts.

## Concurrency

Two workers must never create two stories for the same event:

1. **Queue isolation**: `worker.tasks.assign_story` is routed to a dedicated
   `stories` Celery queue, consumed by exactly one `worker-stories` service
   at `--concurrency=1` (`docker-compose.yml`).
2. **Postgres advisory lock** (the real guarantee, in case (1) is ever
   misconfigured to more than one consumer): `worker.tasks.assign_story`
   takes `pg_advisory_xact_lock(hashtext('tremor:story-assignment')::bigint)`
   as the very first statement of its transaction — every assignment across
   the whole system serializes on one fixed key, for the entire
   read-candidates → assign → write cycle. Released automatically when the
   transaction commits/rolls back. `worker.tasks.merge_stories` takes the
   same lock for its whole merge pass, so a story can never be deleted
   (merged away) while an `assign_story` call is mid-flight joining it — see
   `docs/DECISIONS.md` PE-004 (a race found by independent review, not by
   this phase's own testing).

`worker/tests/test_stories_tasks.py::test_concurrent_assignment_of_near_duplicate_items_creates_one_story`
runs two `assign_story` calls concurrently (via `asyncio.gather`/
`asyncio.to_thread`) on near-duplicate items and asserts exactly one story
results.

## Signal detection (`detection.signals.WindowSignalDetector`)

Every signal's `score` is 0–1 and its `details` carry every number that
produced it (so an analyst — and later the verification agents — can see
*why* it fired, not just that it did).

- **`spike`**: item count in the latest `SIGNAL_WINDOW_MINUTES` (default 60)
  vs. the story's own earlier rate; falls back to a district baseline rate
  (items/hour mentioning that district over the last 7 days) when the story
  is too young to have its own earlier-items baseline. Needs
  `SIGNAL_SPIKE_MIN_COUNT` items in the window and a rate ratio ≥
  `SIGNAL_SPIKE_RATIO`.
- **`fast_spread`**: distinct districts reached within `SPREAD_WINDOW_HOURS`
  of the story's `first_seen`, needs `SPREAD_MIN_DISTRICTS`; `details`
  list the districts in order of first appearance and the growth rate
  (districts/hour).
- **`provocative_language`**: the `PROVOCATIVE_QUARTILE` (default 0.75,
  i.e. upper quartile) of recent items' `inflammatory_score` must clear
  `PROVOCATIVE_SCORE_FLOOR`, with a minimum of `PROVOCATIVE_MIN_ITEMS` items
  — a single angry post is not a signal.
- **`new_claim`**: the story reaches `NEW_CLAIM_MIN_ITEMS` within
  `NEW_CLAIM_HOURS` of its own `first_seen` *and* its centroid isn't similar
  (≥ `NEW_CLAIM_SIMILARITY_CEILING`) to any story whose `first_seen` falls in
  the previous `NEW_CLAIM_LOOKBACK_DAYS`; `details` name the nearest older
  story and its similarity either way.

### Idempotency

Re-running detection for the same story and window must update, not
duplicate, a signal row: migration `423c66eaf4b3` adds a unique index on
`signals (story_id, type, window_start)`, and `worker.tasks.detect_signals`
upserts against it (`ON CONFLICT ... DO UPDATE`).

### Ethics

Every rule above reads only embeddings (cosine similarity), places/districts,
timestamps and the numeric `inflammatory_score`/`toxicity_score` fields —
never `EnrichedItem.entities` or raw text. No signal can fire more or less
readily because of which community, religion, caste or party is named.
`detection/tests/test_ethics.py` constructs two otherwise-identical synthetic
stories differing only in which community is named in a detected entity and
asserts identical signals (type, score and every detail).

## Tasks, queues and the verification hand-off

- `worker.tasks.enrich_item` (Phase B, one addition): after upserting the
  enrichment, sends `worker.tasks.assign_story(item_id)` by name to the
  `stories` queue, behind `STORY_ON_ENRICH` (default `true`).
- `worker.tasks.assign_story(item_id)`: the clustering step above; on success,
  debounces (Redis `SET NX EX SIGNAL_DEBOUNCE_SECONDS`, default 120s) a
  `worker.tasks.detect_signals(story_id)` dispatch, so a burst of items
  landing in the same story triggers a few detections, not one per item.
- `worker.tasks.detect_signals(story_id)`: the signal step above; computes
  the story's **escalation score** (`detection.escalation.
  compute_escalation_score`: a weighted sum of each present signal *type*'s
  highest current score — `spike` 0.30, `fast_spread` 0.25,
  `provocative_language` 0.25, `new_claim` 0.20 — plus +0.05 per additional
  distinct signal type beyond the first, co-occurrence being a stronger
  indicator than one signal alone, clamped to `[0, 1]`) and sends
  `worker.tasks.verify_story(story_id)` once it crosses `VERIFY_THRESHOLD`
  (default 0.6), gated by `VERIFY_ON_SIGNAL` (default `false` — the agents
  phase registers that task; sending it before then would just dead-letter).
  Never re-sends for the same story unless the score has since risen by
  `VERIFY_RESEND_DELTA` (default 0.15; tracked in Redis).
- `worker.tasks.detect_signals_all` (beat, every 10 min): re-checks every
  story whose `last_seen` is within `STORY_ACTIVE_HOURS`.
- `worker.tasks.stories_backfill(limit)`: assigns enriched items with no
  story yet, oldest `published_at` first — the Phase E equivalent of Phase
  B's `enrich_backfill`, for items enriched outside the auto-dispatch path.
- `worker.tasks.merge_stories` (beat, every 30 min): merges active stories
  whose centroids' cosine similarity exceeds `STORY_MERGE_THRESHOLD`
  (default 0.92, deliberately well above the join threshold — merging is
  harder to undo than joining, so it should only catch near-duplicate
  stories the join step itself failed to catch, e.g. two concurrently
  created stories for the same event before the advisory lock was in
  place). Repoints `story_items`, `signals` (dropping the losing story's row
  on a `(type, window_start)` collision with the survivor's) and `alerts` to
  the older (surviving) story, and writes one `audit_log` row. Takes the same
  advisory lock as `assign_story`, for the whole merge pass, so a story can
  never be merged away while an in-flight assignment is joining it — see
  `docs/DECISIONS.md` PE-004 (found by independent review).

## Known limitations

- `Story.area`'s running mean approximates its weight using overall
  `item_count`, not a true located-member count (see above, PE-003).
- A single global cosine-similarity join threshold cannot perfectly separate
  "the same story, differently phrased" from "an unrelated but
  topically-adjacent item" on this fixture; the chosen threshold trades some
  precision for recall on the stories that matter (see "Thresholds and
  calibration" above).
- `eval/stories/report.md`'s numbers use the real `bge-m3` embedder but the
  **fake** toxicity classifier (the real one is a second ~1GB download not
  exercised in this evaluation run) — `provocative_language` is real but
  less calibrated than a fully real-model run would make it.
- All of the above are synthetic-fixture numbers (200 invented posts), not a
  measure of real-world performance.
