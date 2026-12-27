.PHONY: up down migrate seed test lint typecheck gen-api logs

OWNER_DATABASE_URL ?= postgresql+asyncpg://tremor_owner:tremor_owner_dev_pw@localhost:5432/tremor
DATABASE_URL ?= postgresql+asyncpg://tremor_app:tremor_app_dev_pw@localhost:5432/tremor
REDIS_URL ?= redis://localhost:6379/0

## Start the full stack (postgres, redis, api, worker, web) in the background.
up:
	docker compose up -d --build

## Stop the stack and remove its containers (keeps the postgres volume).
down:
	docker compose down

## Apply Alembic migrations against the running postgres container.
migrate:
	cd api && OWNER_DATABASE_URL="$(OWNER_DATABASE_URL)" uv run --project .. alembic upgrade head

## Load the gazetteer, sources, synthetic items and fixture alerts.
seed:
	DATABASE_URL="$(DATABASE_URL)" uv run python api/scripts/seed.py

## Run every test suite (Python, against the real postgres/redis; web).
test:
	DATABASE_URL="$(DATABASE_URL)" REDIS_URL="$(REDIS_URL)" \
		uv run pytest contracts/tests api/tests worker/tests agents/tests enrichment/tests
	cd web && pnpm test

## Lint every package.
lint:
	uv run ruff check .
	cd web && pnpm run lint

## Type-check every package (mypy --strict, tsc --strict).
typecheck:
	uv run mypy contracts/src contracts/tests api/src api/tests api/scripts \
		api/migrations/env.py worker/src worker/tests agents/src agents/tests \
		enrichment/src enrichment/tests eval/enrichment
	cd web && pnpm run typecheck

# --- Phase B: enrichment ---
## Evaluate the real enrichment pipeline against fixtures/gazetteer_gujarat.csv
## and fixtures/synthetic_items.jsonl (requires a seeded database).
eval-enrichment:
	DATABASE_URL="$(DATABASE_URL)" uv run python eval/enrichment/run_eval.py

## Export api/openapi.json and regenerate web/src/api/schema.d.ts from it.
gen-api:
	uv run python api/scripts/export_openapi.py
	cd web && pnpm run gen-api

## Tail logs from the running stack.
logs:
	docker compose logs -f
