.PHONY: up down migrate seed seed-demo test lint typecheck gen-api logs sources-sync ingest-once ingest-fixtures \
	label-sample label-export label-agreement label-typecheck label-test

OWNER_DATABASE_URL ?= postgresql+asyncpg://tremor_owner:tremor_owner_dev_pw@localhost:5432/tremor
DATABASE_URL ?= postgresql+asyncpg://tremor_app:tremor_app_dev_pw@localhost:5432/tremor
REDIS_URL ?= redis://localhost:6379/0
# --- Phase A: ingestion ---
# A real value is required outside tests; see .env.example / docs/INGESTION.md.
AUTHOR_HASH_SALT ?= change-me-before-real-use
# --- end Phase A: ingestion ---

## Start the full stack (postgres, redis, api, worker, web) in the background.
up:
	docker compose up -d --build

## Stop the stack and remove its containers (keeps the postgres volume).
down:
	docker compose down

## Apply Alembic migrations against the running postgres container.
migrate:
	cd api && OWNER_DATABASE_URL="$(OWNER_DATABASE_URL)" uv run --project .. alembic upgrade head

## Load the gazetteer, sources and synthetic items only (no hand-planted demo data).
seed:
	DATABASE_URL="$(DATABASE_URL)" uv run python api/scripts/seed.py

## Like `seed`, but also hand-plants the two demo stories/signals/alerts
## (rumour in Anand, tension in Rajkot) that the dashboard e2e suites expect.
seed-demo:
	DATABASE_URL="$(DATABASE_URL)" SEED_PLANTED=1 uv run python api/scripts/seed.py

## Run every test suite (Python, against the real postgres/redis; web).
test:
	DATABASE_URL="$(DATABASE_URL)" REDIS_URL="$(REDIS_URL)" AUTHOR_HASH_SALT="$(AUTHOR_HASH_SALT)" \
		uv run pytest contracts/tests api/tests worker/tests agents/tests enrichment/tests detection/tests
	cd web && pnpm test

## Lint every package.
lint:
	uv run ruff check .
	cd web && pnpm run lint

## Type-check every package (mypy --strict, tsc --strict).
typecheck:
	uv run mypy contracts/src contracts/tests api/src api/tests api/scripts \
		api/migrations/env.py worker/src worker/tests agents/src agents/tests \
		enrichment/src enrichment/tests eval/enrichment detection/src detection/tests eval/stories \
		eval/agents
	cd web && pnpm run typecheck

# --- Phase B: enrichment ---
## Evaluate the real enrichment pipeline against fixtures/gazetteer_gujarat.csv
## and fixtures/synthetic_items.jsonl (requires a seeded database).
eval-enrichment:
	DATABASE_URL="$(DATABASE_URL)" uv run python eval/enrichment/run_eval.py

# --- Phase E: story/signal detection ---
## Evaluate the real story/signal detection pipeline against the fixtures
## (requires a seeded database — `make seed`). Use EMBEDDER=bge-m3 for real
## clustering numbers (see eval/stories/run_eval.py); defaults to EMBEDDER=fake.
eval-stories:
	DATABASE_URL="$(DATABASE_URL)" uv run python eval/stories/run_eval.py
# --- end Phase E: story/signal detection ---

## Export api/openapi.json and regenerate web/src/api/schema.d.ts from it.
gen-api:
	uv run python api/scripts/export_openapi.py
	cd web && pnpm run gen-api

## Tail logs from the running stack.
logs:
	docker compose logs -f

# --- Phase A: ingestion ---

## Upsert config/sources.yaml into the `sources` table.
sources-sync:
	DATABASE_URL="$(DATABASE_URL)" AUTHOR_HASH_SALT="$(AUTHOR_HASH_SALT)" \
		uv run python -m worker.ingestion.cli sources-sync

## Run one live ingestion cycle over every active source (real connectors, real APIs).
ingest-once:
	DATABASE_URL="$(DATABASE_URL)" REDIS_URL="$(REDIS_URL)" AUTHOR_HASH_SALT="$(AUTHOR_HASH_SALT)" \
		uv run python -m worker.ingestion.cli ingest-once

## Replay fixtures/synthetic_items.jsonl through the real pipeline (no API keys needed).
ingest-fixtures:
	DATABASE_URL="$(DATABASE_URL)" REDIS_URL="$(REDIS_URL)" AUTHOR_HASH_SALT="$(AUTHOR_HASH_SALT)" \
		uv run python -m worker.ingestion.cli ingest-fixtures

# --- end Phase A: ingestion ---

# --- Phase A2: free sources ---

## Run one live cycle over only the key-less sources (GDELT, Google News RSS,
## YouTube channel RSS, Bluesky author feeds, reference feeds) -- no API keys
## needed (Bluesky keyword search still needs BLUESKY_HANDLE/BLUESKY_APP_PASSWORD).
ingest-once-free:
	DATABASE_URL="$(DATABASE_URL)" REDIS_URL="$(REDIS_URL)" AUTHOR_HASH_SALT="$(AUTHOR_HASH_SALT)" \
		uv run python -m worker.ingestion.cli ingest-once-free

# --- end Phase A2 ---

# --- Phase D: labelling tool ---
# `eval/labelling/` isn't part of the uv workspace (see docs/CONTRACTS.md),
# so it isn't in the `test`/`lint`/`typecheck` targets above; `lint` already
# covers it anyway (`ruff check .` scans the whole repo). `label-typecheck`/
# `label-test` are its own equivalents for `eval/labelling/` specifically.

NAME ?= v1
SIZE ?= 400
SAMPLE ?= v1

## Build a stratified labelling sample: eval/labelling/samples/$(NAME).txt.
label-sample:
	DATABASE_URL="$(DATABASE_URL)" uv run python eval/labelling/sample.py --name "$(NAME)" --size "$(SIZE)"

## Export a sample's labels to eval/labelling/exports/ (git-ignored) via the running API.
label-export:
	uv run python eval/labelling/export.py --sample "$(SAMPLE)"

## Inter-rater agreement (Cohen's kappa + raw agreement) for a sample; A/B optional.
label-agreement:
	DATABASE_URL="$(DATABASE_URL)" uv run python eval/labelling/agreement.py --sample "$(SAMPLE)" $(if $(A),--a "$(A)") $(if $(B),--b "$(B)")

## Type-check eval/labelling/ (not wired into the shared `typecheck` target above).
label-typecheck:
	MYPYPATH=eval/labelling uv run mypy eval/labelling --explicit-package-bases --namespace-packages

## Test eval/labelling/ (not wired into the shared `test` target above).
label-test:
	uv run pytest eval/labelling/tests
# --- end Phase D ---

# --- Phase E2 ---
.PHONY: gdelt-probe eval-stories-v2

## Evaluate the real story/signal detection pipeline against the frozen
## held-out set (fixtures/synthetic_eval_v2.jsonl). Use EMBEDDER=bge-m3
## TOXICITY_CLASSIFIER=real for the fully real-model numbers reported in
## eval/stories/report.md.
eval-stories-v2:
	DATABASE_URL="$(DATABASE_URL)" DATASET=v2 uv run python eval/stories/run_eval.py --dataset v2

## One logged, rate-limit-respecting live query against the real GDELT DOC
## API, using config/sources.yaml's own configured query (default: the
## English entry; pass GDELT_PROBE_LANG=hi or GDELT_PROBE_LANG=gu for the
## others). Diagnoses the Wave 2 "GDELT returned 0 items" report - see
## worker/src/worker/ingestion/connectors/gdelt.py's probe docstring and
## docs/DECISIONS.md for what was found running this from this phase's own
## sandbox (reachable, but the configured English query is rejected by
## GDELT itself with "Your query was too short or too long").
GDELT_PROBE_LANG ?= en
gdelt-probe:
	DATABASE_URL="$(DATABASE_URL)" REDIS_URL="$(REDIS_URL)" AUTHOR_HASH_SALT="$(AUTHOR_HASH_SALT)" \
		uv run python -m worker.ingestion.connectors.gdelt "$(GDELT_PROBE_LANG)"
# --- end Phase E2 ---

# --- Phase F: verification agents ---
## Load fixtures/reference_articles_synthetic.jsonl, embed them, run the real
## verification graph over every make seed-demo story, and write
## eval/agents/report.md. Defaults to LLM=fake (scripted, deterministic);
## pass LLM=real (and a reachable model/credentials) for a real-model run.
eval-agents:
	DATABASE_URL="$(DATABASE_URL)" REDIS_URL="$(REDIS_URL)" LLM="$(or $(LLM),fake)" \
		uv run python eval/agents/run_eval.py

## Enqueue worker.tasks.verify_story for one story id (requires the stack up
## and worker-verify running, or run synchronously with CELERY_TASK_ALWAYS_EAGER=1).
verify-story:
	DATABASE_URL="$(DATABASE_URL)" REDIS_URL="$(REDIS_URL)" LLM="$(or $(LLM),fake)" \
		uv run python -c "from worker.tasks.verify import verify_story; import json; print(json.dumps(verify_story.run('$(ID)')))"
# --- end Phase F: verification agents ---
