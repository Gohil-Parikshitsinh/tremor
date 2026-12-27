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
| `Story` | id, title, summary, centroid (len 1024), area, district, first_seen, last_seen, item_count | `StoryDetector.assign` (Phase B) | `SignalDetector`, `Verifier`, API `/v1/stories`, map |
| `Signal` | id, story_id, type, score, window_start, window_end, details | `SignalDetector.detect` (Phase B) | `Verifier` / agents |
| `Evidence` | source, url, snippet, supports, retrieved_at | `EvidenceSearch.search` (agents) | `Verifier`, dashboard |
| `AgentStep` | agent, action, input, output, timestamp | agents' LangGraph nodes | `Alert.reasoning` (audit trail shown in the dashboard) |
| `AlertCandidate` | story_id, risk_score, severity, category, reasoning, evidence | `Verifier.verify` (agents) | whatever persists it as an `Alert` row |
| `Alert` | id, story_id, risk_score, severity, category, status, reasoning, evidence, created_at, reviewed_by, reviewed_at | agents + human review | API `/v1/alerts*`, dashboard |
| `Label` | id, item_id, label, severity, labeller, notes, created_at | labelling tool (Phase D) | eval (Phase H) |
| `GazetteerEntry` | id, name, name_hi, name_gu, aliases, kind, district, lat, lon | `fixtures/gazetteer_gujarat.csv` via `make seed` | `Geocoder` (Phase B) |

Enums (`Literal` types in `contracts.models`): `SourceType` (rss, reddit,
youtube, telegram), `Language` (en, hi, gu, hinglish), `PlaceKind` (state,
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
| `StoryDetector` | `assign(item, candidate_stories) -> Story` | `FakeStoryDetector` | Phase B |
| `SignalDetector` | `detect(story, items) -> list[Signal]` | `FakeSignalDetector` | Phase B |
| `LLMClient` | `complete(prompt, system, temperature) -> str` | `FakeLLMClient` | agents |
| `EvidenceSearch` | `search(query, max_results) -> list[Evidence]` | `FakeEvidenceSearch` | agents |
| `Verifier` | `verify(story, evidence) -> AlertCandidate` | `FakeVerifier` | agents (LangGraph) |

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

Two roles: `tremor_owner` (migrations only, via `OWNER_DATABASE_URL`) and
`tremor_app` (runtime DML, via `DATABASE_URL`) — see `infra/postgres/init.sql`
and `docs/DECISIONS.md` P0-003.

## API (`api/src/api/routers/`)

| Method & path | Request | Response | Notes |
|---|---|---|---|
| `GET /health` | — | `{"status": "ok"}` | no dependencies checked |
| `GET /ready` | — | `{"status": "ready"}` or 503 with per-dependency errors | checks Postgres + Redis |
| `GET /v1/alerts` | query: `status?, severity?, category?, limit, offset` | `Page[Alert]` | |
| `GET /v1/alerts/{id}` | — | `Alert` or 404 | |
| `POST /v1/alerts/{id}/review` | `{action: "approve"\|"dismiss", reviewed_by}` | updated `Alert` or 404 | |
| `GET /v1/stories` | query: `limit, offset` | `Page[Story]` | |
| `GET /v1/stories/{id}` | — | `Story` or 404 | |
| `GET /v1/map/hotspots` | — | `list[Hotspot]` | one point per story with an `area`; carries its highest-risk alert, if any |
| `GET /v1/items` | query: `limit, offset` | `Page[RawItem]` | |
| `POST /v1/labels` | `LabelCreateRequest` | `Label` (201) | |
| `GET /v1/labels/next` | — | `RawItem` or 404 | next item with no `Label` row, oldest `published_at` first |
| `WS /v1/alerts/ws` | — | one `{"type": "snapshot", ...}` message on connect, then stays open | no push updates yet (Phase 0 only ships the contract) |

`Page[T]` is `{items: list[T], total: int, limit: int, offset: int}`.
`api/scripts/export_openapi.py` writes `api/openapi.json` from the live
`FastAPI` app (no server needs to be running); `web`'s `pnpm gen-api` (wrapped
by `make gen-api`) turns that into `web/src/api/schema.d.ts` with
`openapi-typescript`, which `web/src/api/client.ts`'s `openapi-fetch` client
is typed against.

`labels` deliberately has no uniqueness constraint on `item_id`: more than one
labeller can label the same item, which is what Phase H needs to measure
inter-rater agreement. `POST /v1/labels` always inserts a new row.

Known gaps that are **additive** for the phase that needs them — not contract
changes, since nothing here needs `contracts/` or the schema to change:

- Nothing returns a story's member `raw_items` or `signals`. A story-detail
  view needs its own new endpoint; Phase C should add it (e.g. `GET
  /v1/stories/{id}/items`), since `story_items` and `signals` already carry
  everything it needs.
- `Alert` only has `story_id`, not the story's title/area. A dashboard alert
  list that wants both in one call needs a new, Phase C-owned endpoint (or a
  join) rather than the N+1 of calling `/v1/stories/{id}` per alert.
- `GET /v1/items` only takes `limit`/`offset`. Phase D's labelling UI will
  likely want to filter by `language` or `source_id`; add query params there
  rather than changing what `RawItem` means.

## Which phase implements what

- **Phase A (Ingestion):** real `Connector`s (one per source type), writes
  `sources` and `raw_items`.
- **Phase B (Enrichment):** real `Enricher`, `Geocoder`, `Embedder`,
  `StoryDetector`, `SignalDetector`, writes `enrichments`, `stories`,
  `story_items`, `signals`; reads `gazetteer`.
- **Phase C (Dashboard):** builds against every `/v1/*` endpoint above plus
  the WS feed; starts from `web/`.
- **Phase D (Labelling tool):** builds against `/v1/labels`, `/v1/items`,
  `/v1/labels/next`; writes `labels`.
- **agents:** real `LLMClient`, `EvidenceSearch`, `Verifier`, wired into
  `agents/src/agents/graph.py`'s existing two-node graph; produces
  `AlertCandidate`s that something (worker or API) turns into `alerts` rows.
- **Phase H (Eval):** reads `labels` and `alerts` to score the pipeline; see
  `eval/README.md`.
