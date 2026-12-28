# Tremor

A multi-agent early-warning system that detects rumours and rising tension
from public online content (news, Reddit, YouTube, Telegram) in English,
Hindi, Gujarati and Hinglish, verifies candidates with LangGraph agents, and
puts them in front of a human analyst on a map dashboard. Nothing is
auto-published — every alert waits for a human to approve or dismiss it.

This repo is organized so Ingestion, Enrichment/Verification, the Dashboard
and the Labelling tool can all be built in parallel against the contracts,
database schema and fixture data this foundation phase ships. See
`docs/ARCHITECTURE.md` for the full phase plan and `docs/CONTRACTS.md` for
every shared model, interface and API endpoint.

## Quick start

```bash
cp .env.example .env
make up        # build and start postgres, redis, api, worker, web
make migrate   # apply the database schema
make seed      # load the gazetteer, sources and synthetic items
```

Then open http://localhost:5173 (web) or http://localhost:8000/docs (API).

Other targets: `make test`, `make lint`, `make typecheck`, `make gen-api`
(regenerates `web/src/api/schema.d.ts` from the live API), `make logs`,
`make down`.

<!-- Phase E: story/signal detection -->
`make seed` no longer hand-plants demo stories/signals/alerts (see
`docs/DETECTION.md`) — once the worker is running, real items get real
stories and signals from `detection/`. For a dashboard demo or the dashboard
e2e suites, which expect two specific demo alerts, run `make seed-demo`
(`SEED_PLANTED=1`) instead, which does both: everything `make seed` loads,
plus the two hand-planted stories (rumour in Anand, tension in Rajkot) with
their signal and alert.
<!-- end Phase E: story/signal detection -->

<!-- Phase A: ingestion -->
Ingestion-specific targets: `make sources-sync` (upsert `config/sources.yaml`
into `sources`), `make ingest-once` (one live cycle over every active
source — real connectors, real APIs), `make ingest-fixtures` (replay
`fixtures/synthetic_items.jsonl` through the real pipeline, no API keys
needed). See `docs/INGESTION.md` for each connector, required env vars, how
to get each API key, rate limits/quotas, privacy rules, and how to add a
source.
<!-- end Phase A: ingestion -->

<!-- Phase A2: free sources -->
`make ingest-once-free` runs one live cycle over only the sources that need
no API key at all: GDELT news search, Google News RSS, YouTube channel RSS,
Bluesky author feeds, and fact-checker/official-source reference feeds.
Reddit's API is closed to new apps and YouTube's Data API needs billing the
owner doesn't have set up (see `docs/INGESTION.md`'s status note), so this
target is what actually collects real content today. Reference feeds are
evidence for the verification agents (Phase F), not detection input — they
go to `reference_articles`, never `raw_items`.
<!-- end Phase A2: free sources -->

<!-- Phase F: verification agents -->
Once a story's escalation score crosses `VERIFY_THRESHOLD`
(`VERIFY_ON_SIGNAL=true`), `worker.tasks.verify_story` runs the real
LangGraph verification agents (`agents/`) and creates/updates a `pending`
alert with full reasoning and evidence, or drops the story with a recorded
reason — see `docs/AGENTS.md`. Defaults to `LLM=fake` (a deterministic
scripted stand-in, always used in tests/CI); set `LLM=real` plus
`LLM_PROVIDER_MODEL` (a local Ollama model by default, free) for a real run.
`make eval-agents` runs the agents against synthetic fixtures (planted
rumour/tension stories, invented fact-checks) and writes
`eval/agents/report.md`. `make verify-story ID=<story-uuid>` runs one story
synchronously, for manual testing.
<!-- end Phase F: verification agents -->

## Layout

```
api/         FastAPI app — routers, SQLAlchemy models, Alembic migrations
worker/      Celery app; registers the Phase B enrichment tasks
agents/      Phase F: real LangGraph verification agents (LiteLLM-backed LLMClient, hybrid reference-article EvidenceSearch, the full verification graph)
contracts/   Shared Pydantic models, Protocol interfaces, deterministic fakes
enrichment/  Phase B: real Enricher, Geocoder, Embedder and scoring (own package — heavy ML deps stay out of api/worker's own dependency set)
web/         React + Vite dashboard skeleton
eval/        Phase H's (not-yet-built) evaluation suite, plus eval/enrichment/ (Phase B's own eval script + report)
fixtures/    Synthetic dataset + Gujarat gazetteer
docs/        Architecture, contracts reference, decisions log, labelling guide, docs/ENRICHMENT.md (Phase B)
```

<!-- --- Phase B: enrichment --- -->
Phase B adds `make eval-enrichment` (runs `eval/enrichment/run_eval.py`
against the seeded database and `fixtures/`, writing
`eval/enrichment/report.md`) and real `worker.tasks.enrich_item`/
`enrich_backfill` Celery tasks — see `docs/ENRICHMENT.md` for the models used,
how to switch them, CPU cost and known gaps.

<!-- --- Phase E: story/signal detection --- -->
Phase E adds `make eval-stories` (runs `eval/stories/run_eval.py`, writing
`eval/stories/report.md`) and real `worker.tasks.assign_story`/
`detect_signals`/`detect_signals_all`/`stories_backfill`/`merge_stories`
Celery tasks — see `docs/DETECTION.md` for how clustering and signal
detection work, every threshold and why.

## Docs

- `docs/ARCHITECTURE.md` — system diagram, data flow, phase plan
- `docs/CONTRACTS.md` — every model, interface, table and endpoint
- `docs/DECISIONS.md` — non-obvious choices and why
- `docs/LABELLING_GUIDE.md` — how to label an item, for Phase D and anyone
  labelling data by hand
- `docs/ENRICHMENT.md` — Phase B: models used and why, CPU cost, languages
  covered, known gaps, how to switch models
- `docs/DETECTION.md` — Phase E: how story clustering and signal detection
  work, every threshold and why, concurrency/idempotency, known limits
- `docs/AGENTS.md` — Phase F: the verification graph diagram, every node
  and prompt version, the score formula, safety rules, cost controls, how
  to switch models

## Data

Every fixture is synthetic. No real posts, names, phone numbers or usernames
are collected or committed — see `fixtures/README.md`.

<!-- Phase D: labelling tool -->
## Labelling

The labelling tool is its own page: `http://localhost:5173/label.html`
(separate from the dashboard at `/`). It's keyboard-driven — `1`/`2`/`3` for
rumour/tension/normal, `l`/`m`/`h` for severity, `n` notes, `s` skip, `u`
undo, `?` help — and follows `docs/LABELLING_GUIDE.md`.

```bash
make label-sample NAME=v1 SIZE=400   # build a stratified 400-item sample
make label-agreement SAMPLE=v1       # Cohen's kappa between two labellers
make label-export SAMPLE=v1          # export labels (git-ignored; never commit)
```

See `eval/labelling/README.md` for the sampling method, how to re-weight the
two strata when computing precision/recall, and how to run a second-labeller
pass.
<!-- end Phase D -->
