.PHONY: up down migrate seed test lint typecheck gen-api logs \
	label-sample label-export label-agreement label-typecheck label-test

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
		uv run pytest contracts/tests api/tests worker/tests agents/tests
	cd web && pnpm test

## Lint every package.
lint:
	uv run ruff check .
	cd web && pnpm run lint

## Type-check every package (mypy --strict, tsc --strict).
typecheck:
	uv run mypy contracts/src contracts/tests api/src api/tests api/scripts \
		api/migrations/env.py worker/src worker/tests agents/src agents/tests
	cd web && pnpm run typecheck

## Export api/openapi.json and regenerate web/src/api/schema.d.ts from it.
gen-api:
	uv run python api/scripts/export_openapi.py
	cd web && pnpm run gen-api

## Tail logs from the running stack.
logs:
	docker compose logs -f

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
