# Architecture

Tremor is a multi-agent early-warning system: it watches public online content
in English, Hindi, Gujarati and Hinglish, clusters it into stories, flags
rising tension or spreading rumours, verifies the more serious ones with
LangGraph agents, and puts the result in front of a human analyst on a map
dashboard. Nothing is auto-published — every alert sits at `status: pending`
until an analyst approves or dismisses it.

## System diagram

```mermaid
flowchart LR
    subgraph Sources
        RSS[RSS]
        Reddit[Reddit]
        YouTube[YouTube]
        Telegram[Telegram]
    end

    subgraph "Phase A — Ingestion"
        Connector["Connector (per source)"]
    end

    subgraph "Phase B — Enrichment"
        Enricher
        Geocoder
        StoryDetector["Story Detector"]
        SignalDetector["Signal Detector"]
    end

    subgraph agents["agents/ — Verification (LangGraph)"]
        EvidenceSearch["Evidence Search"]
        Verifier
    end

    subgraph "Phase C — Dashboard"
        WebUI["web/ (React + map)"]
    end

    subgraph "Phase D — Labelling tool"
        LabelUI["labelling UI"]
    end

    DB[("Postgres\npgvector + PostGIS")]
    Redis[("Redis\nCelery broker")]
    API["api/ (FastAPI)"]
    Worker["worker/ (Celery)"]

    RSS --> Connector
    Reddit --> Connector
    YouTube --> Connector
    Telegram --> Connector
    Connector -->|raw_items| DB
    Connector -.->|queues jobs via| Redis
    Worker -->|runs| Enricher
    Enricher --> Geocoder
    Enricher -->|enrichments| DB
    Enricher --> StoryDetector
    StoryDetector -->|stories, story_items| DB
    StoryDetector --> SignalDetector
    SignalDetector -->|signals| DB
    SignalDetector -->|triggers| Verifier
    Verifier --> EvidenceSearch
    Verifier -->|alerts, status=pending| DB
    API -->|reads/writes| DB
    API -->|/v1/alerts/ws| WebUI
    WebUI -->|review: approve/dismiss| API
    LabelUI -->|/v1/labels| API
    API --> DB
```

## Data flow

1. **Ingestion (Phase A).** One `Connector` per source type fetches new
   `RawItem`s since a timestamp and writes them to `raw_items`, de-duplicated
   by `content_hash`.
2. **Enrichment (Phase B).** For each new `RawItem`: `Enricher` produces an
   embedding, entities, places (via `Geocoder`) and inflammatory/toxicity
   scores, written to `enrichments`. `StoryDetector` assigns the item to a new
   or existing `Story` (nearest-centroid clustering); `SignalDetector` derives
   `Signal`s (spike, fast spread, provocative language, new claim) for that
   story's current window.
3. **Verification (Phase F).** When a story's escalation score crosses
   `VERIFY_THRESHOLD` (Phase E's `worker.tasks.detect_signals`),
   `worker.tasks.verify_story` runs the real 7-node LangGraph in `agents/`:
   it triages the story's claim, searches `reference_articles` for
   corroborating/contradicting `Evidence` (`agents.evidence.
   ReferenceEvidenceSearch`), fact-checks each item against the claim, and
   deterministically scores the result into an `AlertCandidate` — a risk
   score, severity, category (rumour vs tension) and a full reasoning trail
   (`AgentStep`s). See docs/AGENTS.md for the graph diagram, every node,
   the score formula and the safety rules.
4. **Human review (Phase C).** An `AlertCandidate` becomes an `Alert` row at
   `status: pending`. The dashboard shows it on a map (via `/v1/map/hotspots`)
   and in a list (`/v1/alerts`); an analyst approves or dismisses it
   (`POST /v1/alerts/{id}/review`).
5. **Labelling (Phase D).** Independently of the above, a human labeller pulls
   the next un-labelled `RawItem` (`GET /v1/labels/next`) and submits a
   `Label` (`POST /v1/labels`) — ground truth for Phase H's eval suite, per
   `docs/LABELLING_GUIDE.md`.

## Phase plan

**Wave 1 outcome (see `docs/COORDINATION.md`):** Phases A, B, C and D below
were all built and merged. `StoryDetector`/`SignalDetector` were **descoped
from Phase B to a new Phase E** during Wave 1 — Phase B shipped real
`Enricher`/`Geocoder`/`Embedder` only; `stories`/`signals` rows in the merged
system still came from `make seed`'s hand-planted fixtures, not from real
detection. The table below is kept as originally written (the Phase 0 plan)
with the B row and bullet list annotated to match what actually shipped.

**Phase E outcome:** done — `detection.stories.EmbeddingStoryDetector`/
`detection.signals.WindowSignalDetector` (new `detection/` package) now
produce real `stories`/`story_items`/`signals` from clustering and windowed
thresholds, wired into `worker.tasks.enrich_item`'s hand-off. `make seed` no
longer hand-plants demo stories/signals/alerts; `make seed-demo` still does,
for the dashboard e2e suites. See `docs/DETECTION.md` for the full design
and `eval/stories/report.md` for the evaluation.

**Phase A2 outcome:** done, in parallel with Phase E — `GdeltConnector`,
`BlueskyConnector` and `ReferenceFeedConnector` added alongside Phase A's
existing connectors (Reddit/YouTube/Telegram untouched, still disabled
without credentials). Google News RSS and YouTube-channel RSS reuse the
existing `RssConnector`. Fact-check/official-source feeds write only
`reference_articles` (evidence for a future agents phase's `EvidenceSearch`,
never story/signal detection input). One contract change: `SourceType` +=
`gdelt`, `bluesky`. See `docs/INGESTION.md` for every source and its limits.

| Phase | What it builds | Depends on |
|---|---|---|
| **0 (this one)** | Repo scaffold, Docker stack, DB schema, `contracts/` (models, interfaces, fakes), API skeleton, fixtures, web skeleton, labelling guide, CI | — |
| **A — Ingestion** | Real `Connector` per source type; writes `sources`, `raw_items` | Phase 0's `Connector` protocol + fakes |
| **B — Enrichment** | Real `Enricher`, `Geocoder`, `Embedder`; writes `enrichments`. *(As shipped in Wave 1 — `StoryDetector`/`SignalDetector` moved to Phase E, see note above; `stories`/`story_items`/`signals` are still only `make seed`'s fixtures.)* | Phase 0's interfaces + fakes + `gazetteer` table |
| **E — Story/signal detection** *(added post-Wave-1)* | Real `StoryDetector`, `SignalDetector`; writes `stories`, `story_items`, `signals` from real clustering/thresholds instead of fixtures | Phase B's real `enrichments` |
| **A2 — Free sources** *(added post-Wave-1, parallel to E)* | Real `GdeltConnector`/`BlueskyConnector`/`ReferenceFeedConnector`, Google News/YouTube-channel RSS; writes `sources`/`raw_items` (or `reference_articles` for reference feeds, never `raw_items`) | Phase A's existing connector infrastructure |
| **E2 — Detection tuning** *(added post-Wave-2, parallel to F)* | Retunes Phase E's `EmbeddingStoryDetector`/`WindowSignalDetector` (time decay, anti-chaining, district boost, merge cohesion, distinct-author/min-size signal gates) against a new frozen held-out set (`fixtures/synthetic_eval_v2.jsonl`); no new task/queue/migration; keeps every Phase E guarantee | Phase E's real detector + `fixtures/synthetic_items.jsonl` (v1, tuning) |
| **agents — Verification** *(this row was the Phase 0 plan; see **Phase F** below for what was actually built, post-Wave-1 and post-Phase-E, in parallel with Phase E2)* | Real `LLMClient`, `EvidenceSearch`, `Verifier`; replaces the fakes passed into `agents/src/agents/graph.py`'s existing graph | Phase 0's `agents/` skeleton + Phase B's `Story`/`Signal` output |
| **F — Verification agents** *(added post-Wave-2, parallel to E2)* | Real `LLMClient` (LiteLLM-backed), `EvidenceSearch` (hybrid FTS+vector over `reference_articles`), the full 7-node verification LangGraph; registers `worker.tasks.verify_story`/`embed_references_backfill`; writes `alerts`, `verification_runs` | Phase E's escalation score/signals, Phase A2's `reference_articles`, Phase B's embedder |
| **C — Dashboard** | Real `web/` UI: map, alert list/detail, review actions, live WS updates | Phase 0's API contract (works today against fixture data) |
| **D — Labelling tool** | Real labelling UI | Phase 0's `/v1/labels*` endpoints (works today) |
| **H — Eval** | Scores the pipeline against `labels` | Phases A, B, agents and D's output; see `eval/README.md` |

**Phases A, B (incl. agents), C and D can all start in parallel as soon as
this PR merges** — none of them need to change anything Phase 0 defines, only
implement against it:

- Phase A implements `Connector`, writes `sources`/`raw_items`.
- Phase B implements `Enricher`/`Geocoder`/`Embedder`, writes `enrichments`.
  *(Wave 1: `StoryDetector`/`SignalDetector` descoped to Phase E — see the
  note above the phase table.)*
- agents implements `LLMClient`/`EvidenceSearch`/`Verifier` inside the
  existing LangGraph skeleton.
- Phase C builds the real dashboard against the API endpoints in
  `docs/CONTRACTS.md`, which already return fixture-seeded data.
- Phase D builds the real labelling UI against `/v1/labels*`, same basis.

Phase A/B/agents can develop and test entirely against the `contracts/fakes/`
implementations before any other phase's real code exists; Phase C/D can
develop and test entirely against the fixture-seeded API. Phase H starts once
there is real output from A, B, agents and D to score.

## Out of scope for Phase 0 (left for the phase that owns it)

- Any real ingestion connector (Reddit, RSS, YouTube, Telegram) — Phase A.
- Any real NLP/ML model: embeddings, NER, toxicity/inflammatory scoring,
  geocoding against the gazetteer, story clustering, signal thresholds —
  Phase B.
- Any real LLM call, evidence search API, or LangGraph verification logic
  beyond the two-node skeleton — agents.
- The real dashboard UI/UX (map styling, alert triage flows, live updates) —
  Phase C.
- The real labelling tool UI — Phase D.
- The eval suite itself (`eval/` is an empty package with a README describing
  what it will score) — Phase H.
