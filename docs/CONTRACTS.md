# Contracts

The single reference for every shared model, interface, database table and API
endpoint Tremor's phases build against. If you change any of these, update this
file and every affected test in the same commit (see the repo-level rule in
`docs/DECISIONS.md`'s header).

## Pipeline shape

```
RawItem -> EnrichedItem -> Story -> Signal -> AlertCandidate -> Alert
```

## Pydantic models (`contracts/src/contracts/models.py`)

| Model | Fields | Produced by | Consumed by |
|---|---|---|---|
| `Source` | id, type, name, url, handle, language_hint, active, created_at | Phase A (ingestion config) | API, worker |
| `RawItem` | id, source_id, external_id, url, author_handle_hash, text, language, published_at, collected_at, content_hash | `Connector.fetch` (Phase A) | `Enricher`, API `/v1/items`, `/v1/labels/next`, labelling tool |
| `Place` | name, kind, district, lat, lon, confidence | `Geocoder.geocode` (Phase B) | `Enricher`, map UI |
| `Entity` | text, type, start, end | `Enricher` (Phase B) | dashboard story detail |
| `EnrichedItem` | item_id, embedding (len 1024), places, location, entities, inflammatory_score, toxicity_score, model_versions | `Enricher.enrich` (Phase B) | `StoryDetector`, `SignalDetector` |
| `Story` | id, title, summary, centroid (len 1024), area, district, first_seen, last_seen, item_count | `StoryDetector.assign` (Phase E: `detection.stories.EmbeddingStoryDetector`; `make seed-demo` still hand-plants two stories for the dashboard e2e suites) | `SignalDetector`, `Verifier`, API `/v1/stories`, map |
| `Signal` | id, story_id, type, score, window_start, window_end, details | `SignalDetector.detect` (Phase E: `detection.signals.WindowSignalDetector`; `make seed-demo` still hand-plants signals for the dashboard e2e suites) | `Verifier` / agents |
| `Evidence` | source, url, snippet, supports, retrieved_at | `EvidenceSearch.search` (agents) | `Verifier`, dashboard |
| `AgentStep` | agent, action, input, output, timestamp | agents' LangGraph nodes | `Alert.reasoning` (audit trail shown in the dashboard) |
| `AlertCandidate` | story_id, risk_score, severity, category, reasoning, evidence | `Verifier.verify` (agents) | whatever persists it as an `Alert` row |
| `Alert` | id, story_id, risk_score, severity, category, status, reasoning, evidence, created_at, reviewed_by, reviewed_at | agents + human review | API `/v1/alerts*`, dashboard |
| `Label` | id, item_id, label, severity, labeller, notes, created_at | labelling tool (Phase D) | eval (Phase H) |
| `GazetteerEntry` | id, name, name_hi, name_gu, aliases, kind, district, lat, lon | `fixtures/gazetteer_gujarat.csv` via `make seed` | `Geocoder` (Phase B) |

Enums (`Literal` types in `contracts.models`): `SourceType` (rss, reddit,
youtube, telegram, gdelt, bluesky — `gdelt`/`bluesky` added by Phase A2;
fact-checker/official-source feeds use `rss` with `config.role: "reference"`,
not a new type), `Language` (en, hi, gu, hinglish), `PlaceKind` (state,
district, city, town, area), `SignalType` (spike, fast_spread,
provocative_language, new_claim), `Severity` (low, medium, high),
`AlertCategory` (rumour, tension), `AlertStatus` (pending, approved,
dismissed), `LabelValue` (rumour, tension, normal).

## Protocol interfaces (`contracts/src/contracts/interfaces.py`)

| Interface | Method | Phase 0 fake | Real implementation owner |
|---|---|---|---|
| `Connector` | `fetch(since) -> list[RawItem]` | `FakeConnector` | Phase A (one per source type) |
| `Enricher` | `enrich(item) -> EnrichedItem` | `FakeEnricher` | Phase B |
| `Geocoder` | `geocode(text, language) -> list[Place]` | `FakeGeocoder` | Phase B |
| `Embedder` | `embed(text)`, `embed_batch(texts)` | `FakeEmbedder` | Phase B |
| `StoryDetector` | `assign(item, candidate_stories) -> Story` | `FakeStoryDetector` | Phase E: `detection.stories.EmbeddingStoryDetector` (extends the method with keyword-only `raw_item`/`now`, see docs/DETECTION.md) |
| `SignalDetector` | `detect(story, items) -> list[Signal]` | `FakeSignalDetector` | Phase E: `detection.signals.WindowSignalDetector` (extends the method with keyword-only `published_at`/`now`/`district_baseline_rate`/`older_stories`) |
| `LLMClient` | `complete(prompt, system, temperature) -> str` | `FakeLLMClient` | Phase F: `agents.llm.LiteLLMClient` (real, LiteLLM SDK) / `agents.llm.ScriptedLLMClient` (deterministic, used in tests/CI/eval) |
| `EvidenceSearch` | `search(query, max_results) -> list[Evidence]` | `FakeEvidenceSearch` | Phase F: `agents.evidence.ReferenceEvidenceSearch` (hybrid FTS + pgvector over `reference_articles`, RRF-merged) |
| `Verifier` | `verify(story, evidence) -> AlertCandidate` | `FakeVerifier` | Phase F: the real `agents.graph` LangGraph (its stable public entry point is `agents.graph.run_verification`, not a `Verifier`-shaped object — see docs/DECISIONS.md PF-002 and docs/AGENTS.md) |

Every fake lives in `contracts/src/contracts/fakes/`, is deterministic, and
never touches the network or downloads a model. `contracts/tests/` proves each
one structurally satisfies its Protocol and produces valid models.
`agents/src/agents/graph.py` wires a real (two-node) LangGraph graph over the
`EvidenceSearch`/`Verifier` fakes to prove the agent skeleton actually runs
end to end; Phase B/agents replaces the fakes passed into `build_graph`,
not the graph's shape.

## Database schema

See `api/migrations/versions/892e6ea62868_initial_schema.py` for the
authoritative DDL; ORM models are in `api/src/api/models/`. Tables: `sources`,
`raw_items`, `enrichments`, `stories`, `story_items`, `signals`, `alerts`,
`labels`, `gazetteer`, `audit_log`. Indexes: HNSW (cosine) on
`enrichments.embedding` and `stories.centroid`; GiST on every `geography`
column (`enrichments.location`, `stories.area`, `gazetteer.location` —
created automatically by geoalchemy2, see `docs/DECISIONS.md` P0-010); GIN
trigram on `gazetteer.name`; B-tree on every timestamp column used for
filtering or windowing.

**Phase A2** (`api/migrations/versions/1b51caa0b1be_gdelt_bluesky_source_types_reference_.py`)
adds a `reference_articles` table (`id`, `source_id` fk `sources`, `url`,
`title`, `summary`, `language`, `published_at`, `collected_at`,
`content_hash` unique, `claims text[]`), written directly by
`ReferenceFeedConnector` for fact-checker/official-source feeds. It is
**evidence for the verification agents, not content for story/signal
detection**: rows here are never inserted into `raw_items`, never enriched,
never clustered, and never sampled for labelling — Phase F's
`agents.evidence.ReferenceEvidenceSearch` reads it. Indexes: B-tree on
`published_at`; GIN full-text (`simple` config, so Hindi/Gujarati text is
tokenised on whitespace rather than English-stemmed) over `title`/`summary`.

**Phase F** (`api/migrations/versions/10be29a6504f_verification_runs_and_reference_.py`)
adds `reference_articles.embedding vector(1024) null` (HNSW, cosine —
backfilled by `worker.tasks.embed_references_backfill`, beat, every 10 min,
using Phase B's embedder) and a new `verification_runs` table (`id`,
`story_id` fk `stories`, `trigger_escalation_score`, `started_at`,
`finished_at`, `outcome` enum `alert`/`dropped`/`error`/`skipped_budget`,
`alert_id` fk `alerts` null, `risk_score` null, `drop_reason` null,
`reasoning jsonb`, `evidence jsonb`, `llm_calls jsonb`, `total_cost_usd`,
`error` null) — one row per `worker.tasks.verify_story` run, whatever its
outcome, so every automatic verification is auditable even when it produced
no alert. See docs/AGENTS.md.

Two roles: `tremor_owner` (migrations only, via `OWNER_DATABASE_URL`) and
`tremor_app` (runtime DML, via `DATABASE_URL`) — see `infra/postgres/init.sql`
and `docs/DECISIONS.md` P0-003.

## API (`api/src/api/routers/`)

| Method & path | Request | Response | Notes |
|---|---|---|---|
| `GET /health` | — | `{"status": "ok"}` | no dependencies checked |
| `GET /ready` | — | `{"status": "ready"}` or 503 with per-dependency errors | checks Postgres + Redis |
| `GET /v1/alerts` | query: `status?, severity?, category?, limit, offset` | `Page[Alert]` | |
| `GET /v1/alerts/queue` | query: `status?, severity?, category?, district?, limit, offset` | `Page[Alert]` | **Phase C.** Review-queue view of `/v1/alerts` with a `district` filter added |
| `GET /v1/alerts/{id}` | — | `Alert` or 404 | |
| `POST /v1/alerts/{id}/review` | `{action: "approve"\|"dismiss", reviewed_by, note?}` | updated `Alert` or 404, 409 if already reviewed | **Phase C** added the optional `note`, written to `audit_log` alongside the review |
| `GET /v1/stories` | query: `limit, offset` | `Page[Story]` | |
| `GET /v1/stories/{id}` | — | `Story` or 404 | |
| `GET /v1/stories/{id}/items` | query: `limit, offset` | `Page[RawItem]` | **Phase C.** Fills the "known gap" noted below — story detail's member items |
| `GET /v1/stories/{id}/signals` | — | `list[Signal]` | **Phase C.** Story detail's signals |
| `GET /v1/overview` | — | dashboard summary stats (counts by severity/status, newest high-severity alerts) | **Phase C.** New router, `api/src/api/routers/overview.py` |
| `GET /v1/map/hotspots` | — | `list[Hotspot]` | one point per story with an `area`; carries its highest-risk alert, if any |
| `GET /v1/items` | query: `limit, offset` | `Page[RawItem]` | |
| `POST /v1/labels` | `LabelCreateRequest` | `Label` (201) | |
| `GET /v1/labels/next` | query: `sample?` | `LabelItem` or 404 | next item with no `Label` row, oldest `published_at` first; `LabelItem` is a new, Phase-D-only response shape (additive, not a change to `RawItem`) |
| `GET /v1/labels/progress` | query: `labeller?, sample?` | progress counts (scope, labelled, remaining, by label/language/source_type) | **Phase D** |
| `GET /v1/labels/export` | query: `format, sample?` | label export (CSV/JSONL), no author/handle field | **Phase D** |
| `DELETE /v1/labels/{id}` | query: `labeller` | 204, or 403 if `labeller` doesn't match the label's own `labeller` | **Phase D.** Undo; writes an `audit_log` row (`action=label.delete`) |
| `WS /v1/alerts/ws` | — | one `{"type": "snapshot", ...}` message on connect, then stays open | no push updates yet (Phase 0 only ships the contract; still true after Wave 1) |

`Page[T]` is `{items: list[T], total: int, limit: int, offset: int}`.
`api/scripts/export_openapi.py` writes `api/openapi.json` from the live
`FastAPI` app (no server needs to be running); `web`'s `pnpm gen-api` (wrapped
by `make gen-api`) turns that into `web/src/api/schema.d.ts` with
`openapi-typescript`, which `web/src/api/client.ts`'s `openapi-fetch` client
is typed against.

`labels` deliberately has no uniqueness constraint on `item_id`: more than one
labeller can label the same item, which is what Phase H needs to measure
inter-rater agreement. `POST /v1/labels` always inserts a new row.

**Resolved in Wave 1** (were listed here as known gaps in Phase 0; Phase C
closed all three as new, additive endpoints — no `contracts/` or schema
change needed): a story's member `raw_items` and `signals` are now served by
`GET /v1/stories/{id}/items` and `GET /v1/stories/{id}/signals`; the
dashboard alert queue is served by `GET /v1/alerts/queue` (adds a `district`
filter) rather than N+1 calls to `/v1/stories/{id}`.

Remaining known gap:

- `GET /v1/items` still only takes `limit`/`offset`. Phase D's labelling UI
  instead gets a purpose-built next-item endpoint (`GET /v1/labels/next`,
  with `sample` filtering) rather than extending `/v1/items`'s query params —
  a deliberate choice, not an oversight.

## Which phase implements what

Wave 1 actually built Phases A, B, C and D (this section now reflects what
was merged into `integration`, not just the Phase 0 plan). **Story and
signal detection (`StoryDetector`, `SignalDetector`) were out of scope for
Wave 1 and deferred to Phase E**, even though they were originally listed
under Phase B below — see `docs/DECISIONS.md` for the Wave 1 scope decision
and `docs/COORDINATION.md` for how Phase B's real `Enricher`/`Geocoder`/
`Embedder` were independently verified instead.

- **Phase A (Ingestion):** real `Connector`s (RSS, Reddit, YouTube, Telegram,
  plus a fixture-replay connector), language detection, privacy-preserving
  author hashing, idempotent de-dup; writes `sources` and `raw_items`;
  dispatches `worker.tasks.enrich_item` by name for each newly-inserted item.
- **Phase B (Enrichment):** real `Enricher`, `Geocoder` (gazetteer + `pg_trgm`
  fuzzy matching), `Embedder` (`BAAI/bge-m3`), toxicity/inflammatory scoring;
  registers `worker.tasks.enrich_item`/`worker.tasks.enrich_backfill`; writes
  `enrichments`; reads `gazetteer`. **Does not** implement `StoryDetector`/
  `SignalDetector` — deferred to Phase E (Wave 1 scope decision).
- **Phase C (Dashboard):** 5 screens (overview, map, alert queue, alert
  detail, story detail) against `/v1/alerts*`, `/v1/stories*`, `/v1/overview`,
  `/v1/map/hotspots`, plus the WS feed; owns `web/src/` outside
  `web/src/labelling/` and the `alerts.py`/`stories.py`/`map.py`/`overview.py`
  routers.
- **Phase D (Labelling tool):** stratified sampling (real
  `enrichments.inflammatory_score` as the flagged stratum once Phase B has
  run, keyword fallback otherwise), keyboard-driven UI, Cohen's kappa
  agreement, privacy-safe export; owns `web/label.html`,
  `web/src/labelling/`, and the `items.py`/`labels.py` routers; writes
  `labels`.
- **Phase A2 (Free sources):** adds `GdeltConnector`, `BlueskyConnector` and
  `ReferenceFeedConnector` alongside Phase A's existing connectors (never
  replacing them — Reddit/YouTube/Telegram stay exactly as built, disabled
  without credentials); Google News RSS and YouTube-channel RSS feeds
  through the existing `RssConnector`. Writes `sources`/`raw_items` exactly
  like Phase A's connectors, except `ReferenceFeedConnector`, which writes
  only `reference_articles` and never dispatches `worker.tasks.enrich_item`.
  One contract change: `SourceType` += `gdelt`, `bluesky`.
- **Phase E (Story/signal detection):** real `StoryDetector`
  (`detection.stories.EmbeddingStoryDetector`) and `SignalDetector`
  (`detection.signals.WindowSignalDetector`), new `detection/` workspace
  package; registers `worker.tasks.assign_story`/`detect_signals`/
  `detect_signals_all`/`stories_backfill`/`merge_stories`; writes `stories`/
  `story_items`/`signals` from real clustering/thresholds. `make seed` no
  longer hand-plants demo stories/signals/alerts (`make seed-demo` restores
  that for the dashboard e2e suites). Sends `worker.tasks.verify_story`
  once a story's escalation score crosses a threshold, gated by
  `VERIFY_ON_SIGNAL` (default off). See `docs/DETECTION.md`.
- **Phase E2 (Detection tuning):** retunes Phase E's story clustering (time
  decay, anti-chaining, district boost, merge-cohesion floor) and signal
  gating (`SIGNAL_MIN_STORY_ITEMS`, `SIGNAL_MIN_DISTINCT_AUTHORS`) against a
  new, frozen, held-out evaluation set (`fixtures/synthetic_eval_v2.jsonl`,
  574 posts) built specifically to never be used for tuning — only for
  final measurement; `fixtures/synthetic_items.jsonl` (v1) remains the
  tuning set. No new task, queue or migration; keeps every Phase E
  guarantee (event time, concurrency, idempotency, merge-repoint, ethics)
  unchanged. Also fixed a CI gap (`enrichment/tests` wasn't run since Wave
  1) and the GDELT connector (surfaces GDELT's own error text instead of a
  silent empty result). See `docs/DETECTION.md` and `eval/stories/`.
- **Phase F (Verification agents):** real `LLMClient`
  (`agents.llm.LiteLLMClient`, LiteLLM SDK), `EvidenceSearch`
  (`agents.evidence.ReferenceEvidenceSearch`, hybrid FTS+vector over
  `reference_articles`) and the full 7-node LangGraph
  (`agents.graph.run_verification`) replacing Phase 0's two-node skeleton;
  registers `worker.tasks.verify_story` (queue `verify`) and
  `worker.tasks.embed_references_backfill` (beat); writes `alerts` (create
  or update the one `pending` alert per story) and `verification_runs` (one
  row per run, every outcome). New `worker-verify` compose service. See
  docs/AGENTS.md.
- **Phase H (Eval):** reads `labels` and `alerts` to score the pipeline; see
  `eval/README.md`.
