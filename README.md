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
make seed      # load the gazetteer, sources, synthetic items and fixture alerts
```

Then open http://localhost:5173 (web) or http://localhost:8000/docs (API).

Other targets: `make test`, `make lint`, `make typecheck`, `make gen-api`
(regenerates `web/src/api/schema.d.ts` from the live API), `make logs`,
`make down`.

## Layout

```
api/        FastAPI app — routers, SQLAlchemy models, Alembic migrations
worker/     Celery app skeleton
agents/     LangGraph verification skeleton
contracts/  Shared Pydantic models, Protocol interfaces, deterministic fakes
web/        React + Vite dashboard skeleton
eval/       Phase H's (not-yet-built) evaluation suite
fixtures/   Synthetic dataset + Gujarat gazetteer
docs/       Architecture, contracts reference, decisions log, labelling guide
```

## Docs

- `docs/ARCHITECTURE.md` — system diagram, data flow, phase plan
- `docs/CONTRACTS.md` — every model, interface, table and endpoint
- `docs/DECISIONS.md` — non-obvious choices and why
- `docs/LABELLING_GUIDE.md` — how to label an item, for Phase D and anyone
  labelling data by hand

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
