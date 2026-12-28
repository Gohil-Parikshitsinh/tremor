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
Phase E2 added three more keyword-only, defaulted extensions following the
same rule, but each **disables**, not raises, when omitted (see
`docs/DECISIONS.md` PE2-002/PE2-003 for why these specifically default to
"off" rather than erroring): `EmbeddingStoryDetector.assign`'s
`candidate_members` (anti-chaining) and `WindowSignalDetector.detect`'s
`author_keys` (the distinct-author/source signal gate).

## Story detection (`detection.stories.EmbeddingStoryDetector`)

1. **Candidate retrieval** (done by the task, not the detector): stories
   whose `last_seen` is within `STORY_ACTIVE_HOURS` (default 72h) of the
   item's `published_at`, nearest by cosine distance on `stories.centroid`
   (pgvector HNSW index, `vector_cosine_ops`), top `STORY_CANDIDATES`
   (default 10).
2. **Assignment**: for each candidate, compute
   `cosine_similarity * time_decay(candidate.last_seen, now)`, then add
   `STORY_DISTRICT_BOOST` if the item and candidate share a district; join
   the best-scoring candidate if that score clears the join floor **and**
   the item passes the anti-chaining check below; otherwise start a new
   story.
   - **Time decay** (Phase E2, `STORY_TIME_DECAY_HALF_LIFE_HOURS`, default
     24h): a candidate's raw cosine similarity is multiplied by
     `0.5 ** (hours_since_last_seen / half_life)` before comparing it to the
     floor, so a story that's gone quiet for a long time needs a closer
     match to keep absorbing new items than one that's still actively
     posting — reduces drift in long-lived stories. Set to `0` to disable
     (always 1.0). Measured effect: see "Thresholds and calibration" below.
   - **Join floor**: `STORY_JOIN_THRESHOLD` (default 0.60) normally, but
     `STORY_JOIN_THRESHOLD_SHORT_TEXT` (default 0.55) instead when the raw
     item's text is `STORY_SHORT_TEXT_MAX_CHARS` (default 80) characters or
     fewer — a terse headline's embedding (GDELT/Google-News style, no body
     text) is noisier/less discriminative than a full post's, so a lower
     floor avoids spuriously splitting the same headline, reworded, into
     separate stories. Not exercised by v1 (no headline-only posts there);
     see `eval/stories/report_v2.md` for v2's headline-only event.
   - **District boost**: additive only (never a penalty — see below), raised
     from 0.03 to **0.12** in Phase E2 (measured effect below). It only ever
     changes *which* candidate wins or whether the floor is crossed — it
     never discounts a genuinely better embedding match in favour of a worse
     one in the right district.
   - **Anti-chaining** (Phase E2, `STORY_ANTI_CHAIN_MIN_MEMBER_SIMILARITY`
     default 0.45, `STORY_ANTI_CHAIN_MEMBERS_CHECKED` default 5): even if the
     best candidate clears the (decayed, boosted) join floor against its
     *centroid*, the item must also be similar enough to at least one of
     that story's actual most-central existing members
     (`detection.stories._passes_anti_chain`) — a drifted centroid alone is
     not enough, so a story can't absorb a long chain of only-loosely-related
     items one hop at a time. Skipped entirely (always passes) when the
     caller doesn't supply `candidate_members` — see `docs/DECISIONS.md`
     PE2-003.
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

### Phase E2 retuning (v1 tuning set; `eval/stories/experiments.md` has the
full one-at-a-time experiment log, `eval/stories/report.md` the final
before/after numbers on both v1 and the new held-out `v2` set)

`STORY_JOIN_THRESHOLD` **stays at 0.60** — every attempt to raise it (alone
or combined with the changes below) cost the v1 rumour's recall, the same
tradeoff PE-001 already found. Three changes were kept instead, all measured
on v1 only:

- `STORY_DISTRICT_BOOST` **0.03 -> 0.12**: took both v1 planted events to
  100% share in one model story (from 85.1%/100%) without touching the join
  floor.
- `STORY_TIME_DECAY_HALF_LIFE_HOURS` **24.0** (new): held-out-half B-cubed
  precision rose 0.129 -> 0.157-0.171, background false-signal rate fell, no
  recall cost.
- `STORY_ANTI_CHAIN_MIN_MEMBER_SIMILARITY` **0.45** (new): no measured effect
  on v1 at this floor (every experiment at 0.20-0.45 was numerically
  identical to it being off) — kept anyway as a general anti-drift
  mechanism; it matters more on harder/more diverse real data than v1's 200
  posts can exercise.

Combined, these take v1's full-window B-cubed from P=0.365 R=0.940 F1=0.526
to P=0.390 R=0.972 F1=0.557, and the background false-signal rate from
4/9 (44.4%) to 4/14 (28.6%). On the held-out `v2` set (never used for any of
the above), the same settings take full-window B-cubed from the unchanged-
Phase-E baseline's P=0.724 R=0.982 F1=0.833 to P=0.801 R=0.931 F1=0.861 — but
cost one of v2's four planted events (`rumour_toll_tax`, deliberately the
hardest hard-positive case: 4+ districts, 4 languages) its share, dropping
from 85.0% to 40.0%. See `eval/stories/report.md` for the full honest
discussion of this tradeoff and why it isn't "fixed" here (tuning against v2
is forbidden by design).

### Merge cohesion floor (Phase E2, `STORY_MERGE_MIN_COHESION`, default 0.35)

`worker.tasks.merge_stories` already required the two candidate stories'
*centroids* to clear `STORY_MERGE_THRESHOLD` (0.92). Phase E2 added a second,
members-level check: `detection.stories.merge_keeps_cohesion` computes the
two stories' combined members' mean pairwise cosine similarity and refuses
the merge if it falls below `STORY_MERGE_MIN_COHESION`, even though the
centroids themselves cleared the floor — guards against two small, still-
noisy stories whose centroids happen to land close together despite their
actual members not agreeing with each other. Only fetches members for pairs
that already crossed the centroid-similarity gate (no extra query for every
pair of active stories). See `docs/DECISIONS.md` PE2-004; unit-tested
directly (`detection/tests/test_stories.py`) and via a dedicated worker test
(`worker/tests/test_stories_tasks.py::
test_merge_stories_skips_a_pair_whose_members_are_not_cohesive`) — not
exercised by `eval/stories/run_eval.py`'s in-memory replay, since the merge
pass is a separate periodic task, not part of per-item assignment.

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

**Phase E2 gates, checked before any individual signal** (docs/DECISIONS.md
PE2-002, PE2-005): `WindowSignalDetector.detect` returns **no signal at all**
for a story with fewer than `SIGNAL_MIN_STORY_ITEMS` (default 3) current
members (checked against the actual item list passed in, not a possibly-
stale `Story.item_count`), and, when the caller supplies `author_keys` (per-
item `author_handle_hash`, or `source:{source_id}` when an item has none —
see PE2-002), no signal at all if the story's overall distinct-author count
is below `SIGNAL_MIN_DISTINCT_AUTHORS` (default 2) — one voice repeating
itself isn't organic corroboration. Both gates are no-ops when their inputs
are omitted (existing callers/tests keep working unchanged). `_spike`/
`_fast_spread` additionally re-check distinct authors over just their own
narrower time window (a story's overall authorship can be diverse while its
latest burst isn't).

- **`spike`**: item count in the latest `SIGNAL_WINDOW_MINUTES` (default 60)
  vs. the story's own earlier rate; falls back to a district baseline rate
  (items/hour mentioning that district over the last 7 days) when the story
  is too young to have its own earlier-items baseline. Needs
  `SIGNAL_SPIKE_MIN_COUNT` items in the window, a rate ratio ≥
  `SIGNAL_SPIKE_RATIO`, and (see above) enough distinct authors in that
  window. **Known limitation** (found via `v2`, docs/DECISIONS.md PE2-005):
  a story's own early members are its baseline, so *any* real event that
  starts at zero and organically grows past `SIGNAL_SPIKE_MIN_COUNT` within
  an hour looks "spiky" by this definition, whether or not it's actually
  alarming — not distinguished from a genuine anomalous surge. v1's fixture
  (single-post, non-growing background chatter) never exercised this; v2's
  background events (sizes 1-30, see `fixtures/generators/make_eval_v2.py`)
  do, and 87.1% of v2's background model stories fire a signal as a result
  (`eval/stories/report.md`), almost all of them correctly, purely clustered
  single real (if mundane) events. Not fixed in this phase (tuning
  `SIGNAL_SPIKE_RATIO`/`SIGNAL_SPIKE_MIN_COUNT` against v2 is exactly the
  overfitting the brief forbids); flagged for a future phase to redesign
  (e.g. requiring co-occurrence with `provocative_language`/`fast_spread`
  before escalating, or a cross-story "typical growth for this kind of
  event" baseline instead of the story's own early history).
- **`fast_spread`**: distinct districts reached within `SPREAD_WINDOW_HOURS`
  of the story's `first_seen`, needs `SPREAD_MIN_DISTRICTS` and (see above)
  enough distinct authors among the items considered; `details` list the
  districts in order of first appearance and the growth rate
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
  `docs/DECISIONS.md` PE-004 (found by independent review). Phase E2 added a
  second, members-cohesion check before merging — see "Merge cohesion floor"
  above (PE2-004).

## Known limitations

- `Story.area`'s running mean approximates its weight using overall
  `item_count`, not a true located-member count (see above, PE-003).
- **`spike`/`new_claim` can't tell "a real event organically growing" from
  "an alarming surge"** — see the `spike` entry above and `docs/DECISIONS.md`
  PE2-005; found via the held-out `v2` set, not fixable by this phase's
  one-dataset-at-a-time tuning method without risking overfitting v2.
- `fixtures/synthetic_eval_v2.jsonl`'s planted `spam_burst_claim` shares
  enough alarmist phrasing with `rumour_toll_tax` that the two get merged
  into one model story on both the Phase-E-baseline and Phase-E2-tuned
  detector, defeating the "must fire no signal" check for that one planted
  case (docs/DECISIONS.md PE2-005). A content bug in the frozen fixture, not
  the detector; left as-is (v2 must not be edited after freezing) with a
  `v3` fixture fix recommended for a future phase.
- Phase E2's grouping changes (district boost, time decay, anti-chaining)
  were tuned on v1 only and measurably improve v1 and v2's overall B-cubed
  precision, but cost one of v2's four planted events (the hardest
  hard-positive case, a rumour spread across 4+ districts and 4 languages)
  its detection — see `eval/stories/report.md`'s "Targets: honest
  assessment" for the full tradeoff.
- A single global cosine-similarity join threshold cannot perfectly separate
  "the same story, differently phrased" from "an unrelated but
  topically-adjacent item" on this fixture; the chosen threshold trades some
  precision for recall on the stories that matter (see "Thresholds and
  calibration" above).
- `eval/stories/report.md`'s final Phase E2 numbers use both the real
  `bge-m3` embedder and the real `textdetox/xlmr-large-toxicity-classifier`
  (`TOXICITY_CLASSIFIER=real`) — unlike Phase E's original report, which used
  the fake toxicity classifier.
- All of the above are synthetic-fixture numbers (v1: 200 invented posts;
  v2: 574 invented posts, `fixtures/synthetic_eval_v2.jsonl`), not a measure
  of real-world performance.
