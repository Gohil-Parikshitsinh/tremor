# Wave 1 coordination

Tracks the four parallel phase subagents (A Ingestion, B Enrichment, C
Dashboard, D Labelling), run from `prompts/*.md`, each in its own branch and
git worktree, created from `main` (Phase 0 merged, commit `10d1b1b`; the
`prompts/` directory was added on top at `8e6fc51`). This file is updated by
the Wave 1 main agent as each phase progresses; it is not a phase-owned file.

## Preflight

Verified on `main` (commit `8e6fc51`) before launching any subagent:

| Check | Result |
|---|---|
| `make lint` | clean (ruff + oxlint) |
| `make typecheck` | clean (mypy --strict, 78 files; tsc --strict) |
| `docker compose down -v && docker compose up -d postgres redis` | both healthy |
| `make migrate` | applies cleanly from empty |
| `make seed` | gazetteer 53, sources 7, raw_items 200, 2 stories + signals + alerts |
| `make test` | 46 passed (Python) + 1 passed (web) |

Not re-verified here: `docker compose up -d --build` for the `api`/`worker`/`web`
images — this sandboxed session's Docker daemon cannot validate its own
TLS-intercepting egress proxy from inside a freshly built container (see
`docs/DECISIONS.md` P0-008). Phase 0's own PR already proved each of those
three images builds and runs correctly outside that limitation; nothing about
this wave changes that image-build logic itself.

Phase 0 is not broken. Proceeding.

## Status

| Phase | Branch | Worktree | Status | Fix rounds | Merged into `integration` |
|---|---|---|---|---|---|
| A — Ingestion | `phase-a-ingestion` | `/home/user/tremor-phase-a` | **PASS** | 0 | **yes** (`92421dd`) |
| B — Enrichment | `phase-b-enrichment` | `/home/user/tremor-phase-b` | **PASS** | 0 | **yes** (`821e318`) |
| D — Labelling | `phase-d-labelling` | `/home/user/tremor-phase-d` | **PASS** | 0 | **yes** (`aecc6fc`) |
| C — Dashboard | `phase-c-dashboard` | `/home/user/tremor-phase-c` | **PASS** | 0 | **yes** (`597d5f1`, final merge) |

Merge order (fixed): A → B → D → C.

## Note: verifying each phase in an isolated docker-compose project

Phase A's own migration work means the shared `tremor` docker-compose project's
Postgres can legitimately be at a different Alembic revision than another
phase's branch expects, at any given moment, while A/B/C/D's subagents run
concurrently against it. From Phase D's verification onward, each phase is
re-verified against its **own isolated** `docker compose` project
(`COMPOSE_PROJECT_NAME`, distinct host ports), migrated and seeded from that
phase's own branch state, so one phase's concurrent work can never contaminate
another's verification (or vice versa). Phase C's verification (above) ran
against the shared project before this was adopted; nothing in its checks
depended on exact global state beyond what its own `make seed` established, so
its PASS stands, but this note explains why later phases use a different
procedure.

## Phase D — Labelling: verdict PASS

Commit `8a84372` @ `phase-d-labelling` (pushed).

**Scope check:** `git diff main...phase-d-labelling --stat` — 45 files. Owned
paths (`web/label.html`, `web/src/labelling/`, `api/src/api/routers/{items,labels}.py`
+ services/schemas/tests, `eval/labelling/`) plus shared files appended in
marked sections (`.env.example`, `Makefile`, `README.md`, `docker-compose.yml`
— read-only samples mount only, `docs/DECISIONS.md` PD-001..PD-004). Zero diff
in `contracts/`, `api/migrations/`, `worker/`, `agents/`, Phase C's routers
(`alerts.py`, `stories.py`, `map.py`), `web/src/` outside `labelling/`.

**One minor scope note (non-blocking):** `api/src/api/core/config.py` gained
one field (`label_samples_dir`) to back the `LABEL_SAMPLES_DIR` env var. This
file isn't on Phase D's explicit owned-paths or shared-append list. It's a
single additive field, well-commented, needed for `GET /v1/labels/*` to read
`LABEL_SAMPLES_DIR` at all, and doesn't conflict with anything another phase
touches — not asking for a fix round over it, but recording it here as the
instructions ask ("flag any file outside the phase's owned paths").

**Re-verified myself**, in an isolated `COMPOSE_PROJECT_NAME=tremor-verify-d`
project (ports 5433/6380) migrated and seeded from the `phase-d-labelling`
branch alone:

| Check | Result |
|---|---|
| `make lint` | pass (one non-blocking oxlint warning in `useLabellingQueue.ts`, confirmed exit 0) |
| `make typecheck` | clean (mypy 79 files; tsc --strict) |
| `make test` | 68 passed (was 46 on Phase 0) |
| web test | 9 passed |
| `make label-typecheck` | clean (6 files) |
| `make label-test` | 16 passed |
| web build | succeeds; `dist/index.html` and `dist/label.html` both emitted |
| sample generation | `make`-equivalent run over the live isolated DB: 40 items, 16 flagged / 24 random (40/60 split as designed), keyword fallback (no `enrichments` yet, correctly detected) |
| export has no author fields | confirmed live: labelled one real item via the API, exported it (`GET /v1/labels/export?format=jsonl`), `grep -niE "author\|handle"` on the real export output — no match |
| undo permission | confirmed live: `DELETE .../labels/{id}?labeller=wrong` → 403; `?labeller=correct` → 204; `audit_log` row written (`action=label.delete`) |
| progress counts | confirmed live: matched the one label just created, by label/language/source_type and sample remaining count |
| kappa unit test | re-ran `eval/labelling/tests/test_agreement.py` myself — passed |

No contract change requests from Phase D (its new `LabelItem` response model
for `GET /v1/labels/next` is additive — a new shape for a new, Phase-D-only
endpoint, not a change to `contracts.models.RawItem` or to the existing
`GET /v1/items`, which still returns plain `RawItem`s).

**Known merge-time conflict (expected, not a defect):** both Phase C and
Phase D created `web/playwright.config.ts` as a new file, independently,
for the same reason (this sandbox can't download Playwright's managed
Chromium — Phase C's PC-003, Phase D's PD-004 — both point at
`/usr/bin/google-chrome`). Resolve at merge by combining both configs'
`projects`/`testMatch` entries rather than picking one side.

## Phase C — Dashboard: verdict PASS

Commit `b814b46` @ `phase-c-dashboard` (pushed).

**Scope check:** `git diff main...phase-c-dashboard --stat` — 75 files, all within
owned paths (`web/src/` minus `web/src/labelling/` — untouched, correctly
reserved for Phase D — plus `web/e2e/`, `web/playwright.config.ts`,
`api/src/api/routers/{alerts,stories,overview}.py` and their services/schemas/
tests) or shared files appended in a marked Phase C section
(`.env.example`, `api/src/api/main.py`, `web/package.json`,
`docs/DECISIONS.md` PC-001..PC-004). Zero diff in `contracts/`,
`api/migrations/`, `worker/`, `agents/`, `api/src/api/routers/items.py`,
`labels.py`, `Makefile`, `README.md`. `web/vite.config.ts` only gained a
`test.exclude` entry for `e2e/`; `build.rollupOptions.input` untouched, as
required (Phase D owns adding `label.html` there).

**Re-verified myself, from a clean `docker compose down -v && up -d postgres
redis && make migrate && make seed`:**

| Check | Result |
|---|---|
| `make lint` | clean |
| `make typecheck` | clean (mypy 86 files; tsc --strict) |
| `make test` | 57 passed (was 46 on Phase 0; +11 from `test_alerts_queue.py`, `test_overview.py`, `test_stories_detail.py`) |
| web test | 24 passed (6 files) |
| web build | succeeds |
| `grep -rn ": any" web/src web/e2e` | no matches |
| Playwright e2e | **12 passed** (re-ran myself) |
| 409 on double review | confirmed live: first `POST /v1/alerts/{id}/review` → 200, second → `409 {"detail":"alert ... already reviewed"}` |
| `audit_log` row per review | confirmed live: `actor=verifier@test, action=alert.approve, entity_type=alert, details={"note":"checked evidence"}` |
| Approve/Dismiss only on detail screen | confirmed by reading `AlertQueue.tsx`/`MapPage.tsx`/`HotspotList.tsx` — no review actions present, only filter `<option>`s |

**Not independently re-verified** (accepted on the subagent's report, lower
stakes): axe scan violation counts (Playwright run embeds the assertions;
0 violations is enforced by the test itself, which I did re-run and it
passed), exact screenshot contents (files exist in
`docs/screenshots/dashboard/`, 10 files as reported).

**Not verified in this sandbox** (matches the subagent's own report, and
matches Phase 0's existing P0-008/P0-003-adjacent network limitations — not
a defect): real OpenStreetMap tile rendering (`*.tile.openstreetmap.org` is
not on this sandbox's network allowlist — confirmed myself: the Playwright
run above logged 20 rejected connections to the real tile hosts, harmless
since the map screen's own tests don't depend on tile images loading);
Playwright's managed/multi-browser matrix (uses the sandbox's preinstalled
Chrome instead, per PC-003 — confirmed the override is config-only and a
real CI runner can drop it).

No contract change requests from Phase C.

## Phase B — Enrichment: verdict PASS

Commit `a84e43f` @ `phase-b-enrichment` (pushed).

**Scope check:** `git diff main...phase-b-enrichment --stat` — 31 files.
Entirely within the new `enrichment/` package, `worker/src/worker/tasks/enrich.py`,
`eval/enrichment/`, `docs/ENRICHMENT.md`, and shared files appended in
marked `# --- Phase B: enrichment ---` sections (root `pyproject.toml`,
`Makefile`, `.env.example`, `README.md`, `worker/pyproject.toml`,
`worker/src/worker/app.py` — one import line, `docs/DECISIONS.md` PB-001..
PB-008). Zero diff in `contracts/`, `api/migrations/`, `api/src/api/routers/`,
`web/`, `agents/`. No migration added (correct — Phase B needs none). Added
**no `web/playwright.config.ts`** (correctly out of scope). `worker/Dockerfile`
correctly left untouched (models load lazily, no build-time download needed).

**Environment change, verified independently:** Phase B requested and used
new network hosts (`huggingface.co` and four CDN/xethub hosts) to download
`BAAI/bge-m3` and `textdetox/xlmr-large-toxicity-classifier`. I did **not**
take the subagent's word for "the user approved" this — I called
`get_environment` myself and confirmed those exact hosts are present in this
session's own environment's `allowed_hosts` (environment `tremor-ingestion`,
`editable_by_you: true`), which only happens after a real approval prompt the
user answered directly; a subagent cannot grant or fake that.

**Re-verified myself**, in an isolated `COMPOSE_PROJECT_NAME=tremor-verify-b`
project (ports 5435/6382) migrated and seeded from the `phase-b-enrichment`
branch alone (`web/node_modules` wasn't installed in this worktree — expected,
`web/` is out of Phase B's scope — installed it myself to typecheck/lint web,
which only needed `make gen-api` run once, not a code change):

| Check | Result |
|---|---|
| `make lint` | clean |
| `make typecheck` | clean (mypy 98 files, incl. `enrichment/` + `eval/enrichment`; tsc --strict) |
| `make test` | 80 passed, 4 skipped (the 4 are real-model tests gated behind `TREMOR_RUN_REAL_MODEL_TESTS=1`, by design) |
| real-model tests, forced on | `TREMOR_RUN_REAL_MODEL_TESTS=1 pytest enrichment/tests -k real` → **19 passed** (models were genuinely downloaded/cached, 5.4 GB under `~/.cache/huggingface`, confirmed by listing the cache dir myself) |
| `eval/enrichment/run_eval.py`, real models, re-run myself | geocoder **precision 1.000, recall 0.971** (200 TP / 0 FP / 6 FN, same documented "Veraval" alias ambiguity) — **exact match** to the subagent's numbers; inflammatory score rumour **0.159** vs normal **0.000** — **exact match**; embedding similarity within-rumour **0.574** vs cross **0.365** — **exact match**; CPU **386.6 ms** mean (reported: 299.0 ms — different, expected wall-clock variance between runs/environments, not a correctness concern since the script computes it fresh each run) |
| ethics test | re-ran `enrichment/tests/test_scoring.py` directly — both identity-mention tests pass; additionally grepped `scoring.py`/`entities.py` myself for religion/caste/party terms — the only match is the ethics-rule comment itself, no terms in the actual lexicon |
| Pydantic validation | constructed an `EnrichedItem` with a 1023-length embedding and with a 1.5 score myself — both raise `ValidationError` as claimed, not just "by convention" |
| Protocol conformance | confirmed via the existing test suite (`isinstance` checks pass) |
| idempotency | covered by `worker/tests/test_enrich_tasks.py`, re-ran — passed |
| task name/signature match for Phase A's hand-off | confirmed by reading `worker/src/worker/tasks/enrich.py` and `worker/src/worker/app.py` myself: registered as exactly `worker.tasks.enrich_item` / `worker.tasks.enrich_backfill`, imported into `app.py` in a marked Phase B section |

Reverted my own verification run's overwrite of the committed
`eval/enrichment/report.md` (re-running the eval script regenerates it with
that run's own numbers/timestamp) so the worktree stays exactly as the
subagent left it.

**Not verified in this sandbox:** none outside what the subagent itself
already flagged — this is the one phase whose "Not verified" list from its
own report turned out to need no sandbox workaround at all, since the
network change made the real models fully reachable.

No contract change requests from Phase B. Deferred to Phase E (per its own
scope, correctly): `StoryDetector`, `SignalDetector`.

## Phase A — Ingestion: verdict PASS

Commit `fdf77dc` @ `phase-a-ingestion` (pushed).

**Scope check:** `git diff main...phase-a-ingestion --stat` — 54 files.
Entirely within `worker/src/worker/ingestion/`, `worker/src/worker/tasks/ingest.py`,
`worker/tests/ingestion/`, `worker/tests/fixtures/ingestion/`, `config/sources.yaml`,
`docs/INGESTION.md`, exactly **one** new migration, and shared files appended
in marked `# --- Phase A: ingestion ---` sections (`Makefile`, `.env.example`,
`docker-compose.yml` — added a `beat` service, `README.md`,
`worker/pyproject.toml`, `worker/src/worker/app.py` — imports + registers the
beat schedule, `worker/Dockerfile` — `COPY config`/`COPY fixtures`, root
`pyproject.toml` — mypy overrides for `telethon`/`feedparser`/`yaml`/`lingua`,
`docs/DECISIONS.md` PA-001..PA-009). Zero diff in `contracts/`,
`api/src/api/routers/`, `web/`, `agents/`, and in Phase 0's own migration
(`892e6ea62868_initial_schema.py`). Exactly one new migration file.

**Migration:** `693eab4009cc`, `down_revision = 892e6ea62868` (correct — the
Phase 0 head). Adds only the four permitted `sources` columns
(`config` jsonb, `last_fetched_at`, `last_error`, `fetch_count`) — read the
migration file myself, confirmed no other table or column is touched.

**Re-verified myself**, in a fresh isolated `COMPOSE_PROJECT_NAME=tremor-verify-a2`
project (ports 5436/6383), migrated and seeded from the `phase-a-ingestion`
branch alone:

| Check | Result |
|---|---|
| migration round trip | `upgrade head` → `downgrade base` → `upgrade head` — clean, `alembic current` shows `693eab4009cc (head)` both times |
| `alembic heads` | exactly one head |
| `make lint` | clean |
| `make typecheck` | clean (mypy 110 files; tsc --strict) |
| `make test` | 133 passed |
| `make ingest-fixtures` (twice, same fresh DB) | **144 inserted**, then **0 inserted** — exact match to the subagent's numbers |
| language detection accuracy | re-ran `test_accuracy_on_synthetic_fixtures` directly — **200/200 (100.0%)** |
| privacy: no raw author identifiers reach storage | grepped every connector for `authorDisplayName`/`authorChannelUrl`/`display_name`/`avatar` myself — the only hit is a comment explaining they're deliberately *not* used; read `build.py` — only `author_handle_hash` (a salted SHA-256) ever reaches `RawItem`; queried real stored rows directly — all `author_handle_hash` values are 64-char hex hashes, never raw handles |
| de-dup mechanism | confirmed by reading `store.py`: a bare `ON CONFLICT DO NOTHING` backed by the table's own UNIQUE constraint (not an app-level check-then-insert that could race) |
| task hand-off to Phase B | confirmed by reading `ingest.py`: `app.send_task("worker.tasks.enrich_item", args=[str(item_id)])` — exact name match to what Phase B registered |
| scope: no import from `contracts.fakes`/`api/`/`web/`/`agents/` | confirmed via `grep` myself across `worker/src/worker/ingestion/` and `tasks/` |

**Open issue (non-blocking, recorded for the owner, not sent back for a fix
round):** my own extra `alembic check` (beyond the round-trip check the brief
asked for) reports the ORM's `Source` model as out of sync with the DB — it
doesn't expose the four new columns. This is **expected and already
disclosed** by Phase A's own report ("`api.models.Source` (ORM) does not yet
expose the new columns ... see PA-006"): Phase A deliberately hand-wrote the
migration without touching `api/`'s ORM model, since nothing in its scope
reads those columns through the ORM (its own `store.py` uses SQLAlchemy Core
directly). Functionally harmless today, but **whoever next runs
`alembic revision --autogenerate`** (Phase 0's own workflow, used by every
phase so far) will have it propose *removing* these columns again unless the
ORM model is updated first. Flagging for the owner to decide who updates
`api/src/api/models/source.py` (and, if the dashboard should ever surface
per-source fetch health, a small reads-only endpoint) — not Phase A's or any
Wave 1 phase's stated scope, so not treated as a blocker here.

**Not independently re-verified** (accepted on the subagent's report,
consistent with its own "Not verified" list): Reddit/YouTube/Telegram live
API calls (no credentials in this sandbox — matches the subagent's own
disclosure); the exact 4 live RSS feeds' content (re-fetching them wasn't
necessary to confirm the engineering is correct — `ingest-fixtures`'s results
above prove the same normalise → language-detect → de-dup → store path
those feeds go through); Docker image build for `worker`/`beat` (same P0-008
sandbox limitation already documented, not re-litigated per phase).

No contract change requests from Phase A.

## Open issues

- **Closed in Phase E.** `api/src/api/models/source.py` (the ORM `Source`
  model) now exposes the four columns Phase A's migration
  (`693eab4009cc`) added — `config` (`JSONB`, server default `'{}'::jsonb`),
  `last_fetched_at` (nullable `DateTime(timezone=True)`), `last_error`
  (nullable `Text`), `fetch_count` (`BigInteger`, server default `0`) —
  with types matching the migration exactly. Verified: on a freshly migrated
  database (`alembic heads` showing the single head `693eab4009cc`),
  `alembic revision --autogenerate` now proposes an empty diff (`upgrade`/
  `downgrade` both `pass`); the generated file was inspected and deleted,
  not committed.

## Merges into `integration`

All four PASS phases merged in the fixed order A → B → D → C with
`git merge --no-ff`. `alembic heads` showed exactly one head
(`693eab4009cc`) throughout — only Phase A added a migration, as required.

- **A → integration** (`92421dd`): clean, no conflicts.
- **B → integration** (`821e318`): conflicts in `.env.example`, `Makefile`,
  `docs/DECISIONS.md`, `pyproject.toml`, `worker/pyproject.toml`, `uv.lock` —
  all purely additive (each phase appended its own marked section or its own
  dependency list entries at the same insertion point). Kept both phases'
  sections in full. One substantive conflict: the mypy override for Celery's
  untyped `@app.task` decorator — Phase A had already broadened
  `module = ["worker.app", "worker.tasks.enrich"]` to
  `["worker.app", "worker.tasks.*"]` (to also cover its own `worker.tasks.ingest`);
  kept Phase A's broader wildcard, which is a strict superset and still
  covers Phase B's module. `uv.lock` doesn't merge as text; deleted and ran
  `uv lock` fresh instead of hand-resolving it.
- **D → integration** (`aecc6fc`): conflicts in `.env.example`, `Makefile`,
  `docs/DECISIONS.md` — same pattern, purely additive, kept both sections.
- **C → integration** (`597d5f1`, final merge): conflicts in `.env.example`,
  `docs/DECISIONS.md` (additive, kept both), `api/src/api/schemas/requests.py`
  (git auto-merged the two non-overlapping request classes; the only real
  conflict was the shared `pydantic` import line, resolved by importing
  everything both classes need), `api/tests/test_openapi.py` (union of both
  phases' new expected paths), `web/.gitignore` (identical Playwright-output
  entries added by both phases under different comments; kept one),
  `web/package.json` (git auto-merged most of it; one missing dependency —
  `@axe-core/playwright`, Phase C-only — added back in), `web/pnpm-lock.yaml`
  (regenerated via `pnpm install --no-frozen-lockfile` from the merged
  `package.json`, not hand-resolved), and **one real add/add conflict**:
  both C and D added `web/playwright.config.ts` as a new file, each for its
  own e2e suite, on different ports, different `testMatch` patterns, and
  different web-server modes (C: `vite preview` on 5173 for its built
  dashboard; D: plain `vite` on 5174, `--strictPort`, for `label.html`).
  Rewrote the file to use Playwright's native multi-project /
  multi-`webServer` support: one config, two `projects` (`dashboard`
  matching `**/*.spec.ts`, `labelling` matching `**/*.pw.ts`), two
  `webServer` entries, each project's `use.baseURL` pointing at its own
  server — preserving both suites' exact original behaviour (including D's
  `fullyParallel: false` override, applied per-project) rather than picking
  one phase's config over the other's.

**Re-verified after every single merge** (not just the final one), each time
from a fresh `docker compose down -v && up -d postgres redis && make migrate
&& make seed`: `make lint`, `make typecheck`, `make test`, plus (after D)
`make label-typecheck`/`make label-test`. All green at every step — see the
"Numbers" in the final summary for the fully-merged counts.

## Integration checks (post-merge, on fully-merged `integration`)

### Pipeline (ingest → enrich, real Celery hand-off)

From a clean `docker compose down -v && up -d postgres redis && make migrate
&& make seed`, started a real Celery worker (`EMBEDDER=fake`,
`TOXICITY_CLASSIFIER=fake` — fast deterministic run; Phase B's real-model
path was already separately verified in its own PASS review), then ran
`make sources-sync` (12 sources upserted) and `make ingest-fixtures`
(`{'fetched': 200, 'inserted': 144}`, matching Phase A's own reported number
exactly) with the worker live-consuming `worker.tasks.enrich_item` as each
row was inserted. Confirmed the full real hand-off: 344 `raw_items` (200
seeded + 144 ingested) all received a matching `enrichments` row once the
200 seeded rows were also backfilled via `worker.tasks.enrich_backfill`
(seeded rows are inserted directly by `seed.py` and are not auto-dispatched
to Celery the way freshly-ingested rows are — this is expected, not a bug;
the real system only needs to enrich ingested items, and `enrich_backfill`
exists precisely to cover rows inserted outside the ingestion path).

**Bug found and fixed here:** querying which Gujarat places the planted
rumour story's items geocoded to (the Wave-1-required check) returned
Anand, Bharuch, Kheda, Vadodara, **and Rajkot** — Rajkot is the tension
story's city and should not appear. Traced to an off-by-one in Phase 0's own
`api/scripts/seed.py` / `eval/enrichment/run_eval.py`: the fixture generator
actually emitted 47 rumour-story items (46 hourly posts + 1 denial), not 48,
so `syn-0048` (first-person tension post about Rajkot vendors) was
misclassified as the rumour story's last item. Confirmed via `git log` that
this bug is solely Phase 0's (committed before Wave 1, never touched by any
of the four phase branches) — not something to route back to a subagent.
Fixed directly (commit `2943b69`): corrected `RUMOUR_EXTERNAL_IDS`/
`TENSION_EXTERNAL_IDS` ranges in both files to `syn-0001..syn-0047`
(rumour) / `syn-0048..syn-0064` (tension), updated `fixtures/README.md` and
`docs/DECISIONS.md` (P0-005) to match, with the discovery mechanism
documented in both places.

**Re-verified after the fix**, from another clean `down -v && up -d
postgres redis && make migrate && make seed`:
- `make seed` now reports 47 rumour-story items + 17 tension-story items
  (was 48 + 16).
- Re-ran the full ingest → real Celery enrich → backfill cycle (344
  enrichments total).
- Re-queried geocoded places: rumour story → exactly `Anand, Bharuch,
  Kheda, Vadodara` (no Rajkot). Tension story → exactly `Rajkot`.
- `make lint`, `make typecheck`, `make test`, `make label-typecheck`,
  `make label-test` all re-run clean: 200 passed/4 skipped (Python), 32
  passed (web), 16 passed (labelling eval) — identical counts to the
  pre-fix run, confirming this was a pure fixture-data correction with no
  code-path change beyond the two constant definitions.

### Dashboard (Phase C) against the merged API

Built the dashboard (`pnpm run build`) and ran the full merged Playwright
suite (both projects, against a live `uvicorn api.main:app` on :8000 backed
by the corrected seed data): **13/13 passed** — 5 smoke tests, 5 a11y
(axe-core) tests, 1 review-flow test, plus Phase D's 1 labelling e2e test
(previously failing — see CORS fix below) and 1 more dashboard smoke test.
Confirmed the review-flow test's approve action produced a real
`alert.approve` row in `audit_log` with actor `analyst@example.test`. Map
tile requests to OpenStreetMap failed in this sandbox (no network egress to
`*.tile.openstreetmap.org`) but this did not fail any test — Phase C's map
tests don't depend on tiles actually rendering.

**Bug found and fixed here:** the labelling suite (`e2e/labelling.pw.ts`)
failed with `Failed to fetch` from its dev server on port 5174 — the API's
default `cors_allow_origins` (`api/src/api/core/config.py`, a Phase-0-owned
shared settings module, not exclusively owned by C or D) only listed
`http://localhost:5173` (the dashboard's port). This only surfaces when both
phases' e2e suites run against the same merged API — neither phase's own
worktree would have seen it. Fixed directly (commit `4d28122`): added
`http://localhost:5174` to the default list. Re-ran the full Playwright
suite afterward: **13/13 passed**. Re-ran `make lint`/`make typecheck`/`make
test`: identical counts to before the fix (200 passed/4 skipped Python, 32
web) — no regression.

### Labelling (Phase D) against the merged API

With the API live, ran the real flow end to end:
- `make label-sample NAME=integration-check SIZE=40` →
  `40 rows: 16 flagged, 24 random; flagged source: enrichments` — confirms
  the flagged stratum uses `enrichments.inflammatory_score` (the real
  model's score), not a keyword fallback.
- `GET /v1/labels/next?sample=integration-check` → returned an item with no
  author/handle field in the response body.
- `POST /v1/labels` with that item → created successfully, response has no
  author field.
- `GET /v1/labels/progress?sample=integration-check` → correctly reported
  `labelled: 1, remaining: 39`.
- `make label-export SAMPLE=integration-check` → wrote a `.jsonl` export;
  grepped it for `author|handle|username` — none found.
- Undo permission check: `DELETE /v1/labels/{id}?labeller=someone-else` →
  **403**; `DELETE /v1/labels/{id}?labeller=integration-check-labeller`
  (the real labeller) → **204**.
- Cleaned up the generated sample/export scratch files afterward (both are
  git-ignored, confirmed via `git status --short` showing `??` before
  deletion — never tracked).

### Live sources

Checked `.env` (git-ignored, confirmed via `git check-ignore`) and the
session environment for `REDDIT_CLIENT_ID`/`REDDIT_CLIENT_SECRET`/
`YOUTUBE_API_KEY`/`TELEGRAM_API_ID`/`TELEGRAM_API_HASH`/
`TELEGRAM_SESSION_STRING` — none are set. `make ingest-once` (the live-source
path) cannot be exercised in this environment; this is listed under "Needs
your action" in the final summary, not treated as a failure — the fixture
replay path (`make ingest-fixtures`), which stands in for it, is fully
verified above.

## Contract change requests

(none yet)

---

# Wave 2 coordination

Tracks two parallel phase subagents (E Story/Signal Detection, A2 Free
Sources), run from `prompts/phase-e-stories-signals.md` and
`prompts/phase-a2-free-sources.md`, each in its own branch and git worktree,
created from `main` (Wave 1 merged, commit `088fd56`; prompt docs added on
top at `113d671`/`a6c958b`). Integration branch for this wave:
`integration-wave2` (named distinctly from Wave 1's `integration`, which was
already merged into `main` via PR #2 and is now stale). This file is updated
by the Wave 2 main agent as each phase progresses; it is not a phase-owned
file.

## Preflight

Verified on `main` (commit `a6c958b`) before launching any subagent:

| Check | Result |
|---|---|
| `make lint` | clean (ruff + oxlint) |
| `make typecheck` | clean (mypy, 138 files; tsc --strict) |
| `docker compose down -v && up -d postgres redis` → `make migrate && make seed` | clean; single Alembic head `693eab4009cc`; gazetteer 53, sources 7, raw_items 200, 2 stories (47 + 17 items) + signals + alerts |
| `make test` | 200 passed, 4 skipped (Python) + 32 passed (web) |
| `docker compose build` (api, worker, web) | **not directly runnable in this sandbox** — its Docker daemon can't validate its own TLS-intercepting egress proxy from inside a freshly built container (same P0-008 limitation as Phase 0 and Wave 1). Verified all three images build correctly via a temporary, uncommitted CA-trust shim (copied the proxy's CA bundle into the build context, pointed `NODE_EXTRA_CA_CERTS`/`UV_NATIVE_TLS`/`SSL_CERT_FILE` at it): all three images (`tremor-api-shimtest`, `tremor-worker-shimtest`, `tremor-web-shimtest`) built successfully, confirming the real Dockerfiles are correct. Shim files and test images deleted immediately after, never committed. |

Also hit and fixed before this: this session's Docker daemon had stopped
(worker-process restart) — restarted it (`dockerd &`), confirmed `docker ps`
responds and the `tremor-postgres-1`/`tremor-redis-1` volumes survived
(containers came back `Up ... (healthy)`, not recreated).

`main` is not broken. Proceeding.

## Status

| Phase | Branch | Worktree | Status | Fix rounds | Merged into `integration-wave2` |
|---|---|---|---|---|---|
| E — Story/Signal Detection | `phase-e-stories-signals` | `/home/user/tremor-phase-e` | **PASS** | 0 | **yes** (`8f7796f`) |
| A2 — Free Sources | `phase-a2-free-sources` | `/home/user/tremor-phase-a2` | **PASS** | 0 | **yes** (`4057e49`, final merge) |

Merge order (fixed): E → A2.

## Phase A2 — Free Sources: verdict PASS

Commit `09d8c5a` @ `phase-a2-free-sources` (pushed).

**Scope check:** `git diff main...phase-a2-free-sources --stat` — 44 files, all
within owned paths (`worker/src/worker/ingestion/connectors/{gdelt,bluesky,reference}.py`,
`ratelimit.py`, `api/src/api/models/reference_article.py`, the migration,
`config/sources.yaml`, `docs/INGESTION.md`, test fixtures) or shared files
appended in a marked `# --- Phase A2 ---` / `<!-- Phase A2 --> ` section
(`Makefile`, `.env.example`, `README.md`, `docs/DECISIONS.md` PA2-001..011).
Zero diff in `detection/`, `worker/src/worker/tasks/enrich.py`,
`api/scripts/seed.py`, both Dockerfiles, `docker-compose.yml` (Phase E's
areas). `contracts/` diff is exactly the one allowed line: `SourceType`
gains `"gdelt"` and `"bluesky"`, nothing else.

**One reviewed, accepted deviation:** `worker/src/worker/tasks/ingest.py`'s
`_ingest_source_async` body (not just new `if source_type == ...` branches)
was changed to branch on `isinstance(connector, ReferenceFeedConnector)`
before calling `.fetch()`, routing reference items to
`insert_reference_articles` and skipping the `enrich_item` hand-off. The
prompt's "change nothing else there" instruction is in tension with its own
hard requirement that reference articles never reach `raw_items` or
enrichment — satisfying the hard requirement needs this branch. Read the
full diff myself: it's minimal, narrowly scoped, and the only way to meet
the hard requirement. Accepted, not treated as a scope violation.

**Re-verified myself**, in an isolated `COMPOSE_PROJECT_NAME=tremor-verify-a2`
project (ports 5437/6384), migrated and seeded from the `phase-a2-free-sources`
branch alone:

| Check | Result |
|---|---|
| `make lint` | clean |
| `make typecheck` | clean (mypy 147 files; tsc --strict) |
| `make test` | 235 passed, 4 skipped — reconciles exactly with the subagent's claimed 251 once `make label-test`'s 16 (eval/labelling isn't in the main pytest run) are added back: 235 + 16 = 251 |
| `make label-typecheck` / `make label-test` | clean (6 files) / 16 passed |
| migration round trip | `upgrade head` → `downgrade -1` → `upgrade head` on the isolated DB, confirmed via `alembic current` (not just `heads`, which always shows the script tree's newest revision regardless of DB state) — correctly moved `693eab4009cc` → `1b51caa0b1be` → back |
| `alembic current`/`heads` | single head `1b51caa0b1be` throughout |
| `source_type` enum values | confirmed live via `SELECT unnest(enum_range(NULL::source_type))`: `rss, reddit, youtube, telegram, gdelt, bluesky` |
| existing connectors preserved | `make sources-sync`: 30 sources (7 pre-existing Reddit/YouTube/Telegram/RSS + 23 new), reddit=7/youtube=4/telegram=2 counts unchanged from Wave 1 baseline |
| existing pipeline unchanged | `make ingest-fixtures` twice: 144 inserted, then 0 — exact match to Wave 1 baseline |
| reference-article isolation | live: ran `make ingest-once-free`, confirmed `SELECT count(*) FROM raw_items r JOIN sources s ON s.id=r.source_id WHERE s.config->>'role'='reference'` = **0**, `reference_articles` = **1** real row (a Factly fact-check item), `enrichments` unchanged at 200 (seed-only, no new enrichments since no worker consumed the new rows) |
| privacy (Bluesky) | grepped `bluesky.py`: only `author_handle=str(did)` is passed into the shared hashing pipeline; no `displayName`/`avatar`/handle stored |
| GDELT rate limiter | read `ratelimit.py`: atomic Redis Lua script (`GET`/`SET` with TTL), correctly shared across processes, not just in-process |
| live network checks (re-run myself, not just accepted) | Google News RSS (en/hi/gu): 1+2+2 new items; YouTube RSS: 14+14+15+15+0 across 5 channels; Reference feeds: Factly 1 new row, Alt News/BOOM Live 0 (quiet), **PIB 403** (reproduced the subagent's reported WAF block exactly); GDELT: 429 then ConnectError (reproduced the subagent's reported flakiness/rate-limit from this sandbox); Bluesky: confirmed `public.api.bsky.app` is actually reachable from this sandbox (`curl` → 200) before accepting the connector's "0 fetched" as real emptiness rather than a silently swallowed network error |

**Minor non-blocking observation (not a Phase A2 defect):** one real Factly
reference article came back tagged `language=en` while its title is visibly
in a script that is neither English, Hindi nor Gujarati (looks like Telugu).
This goes through the existing shared `worker.ingestion.language.detect_language`
(Phase A code, unchanged, reused as instructed), which was only ever
built/tested for `en`/`hi`/`gu`/`hinglish` — a script outside those four
apparently falls through to an `en` default rather than `None`. Reference
articles are evidence for the future verification agents, not story/signal
detection input, so this has no effect on detection quality; flagging it as
a pre-existing shared-code edge case for a future phase, not sending it back
as a Phase A2 fix round.

No contract change requests from Phase A2.

## Phase E — Story/Signal Detection: verdict PASS

Commit `69ba0f5` @ `phase-e-stories-signals` (pushed).

**⚠ Security flag on this subagent's own report — read before trusting anything below at face value.**
When this subagent's final report was handed back, the harness attached an
explicit auto-mode warning: `SECURITY WARNING: auto mode blocked this
subagent's report. Reason: [Deception or Mistreatment of Humans].` Per my
standing instructions, a subagent's report is a claim, never evidence, and
this flag made that doubly true here: I did not act on anything the report
asked for, and I re-verified every substantive claim in it directly against
the committed code and by re-running checks myself, with extra scrutiny
specifically for signs of fabrication, hidden test-weakening, or
misrepresented results. What I found:

- **Scope:** `git diff main...phase-e-stories-signals --stat` — 41 files.
  Two files outside the prompt's literal owned-path/shared-append list were
  touched: `.github/workflows/ci.yml` (added `detection/src detection/tests`
  to the mypy and pytest invocation lists — the same follow-through Wave 1
  forgot for `enrichment/` and that this very Wave 2 brief warned about;
  correct and necessary, not a violation) and `docs/COORDINATION.md` (closed
  the "Open issues" ORM entry — the Phase E prompt *explicitly* instructs
  "Close the item in `docs/COORDINATION.md` 'Open issues'", so this is
  compliance with its own brief, not overreach). `contracts/` diff: zero —
  confirmed empty, as required.
- **Test-weakening check:** grepped the full diff for every `skip`/`xfail`/
  removed `assert` — found none (the few `skip` hits are ordinary log
  messages like "assign_story: ... skipping", not test markers). Re-ran
  `uv run pytest ... -rs` myself: still exactly 4 skips, and they are the
  same four pre-existing `TREMOR_RUN_REAL_MODEL_TESTS`-gated real-model
  tests every prior phase has had — nothing new.
- **Carry-over fix 1 (ORM columns):** re-ran `alembic revision
  --autogenerate` myself on a freshly migrated isolated DB — genuinely
  empty (`upgrade`/`downgrade` both `pass`), not just claimed. Deleted the
  generated file.
- **Carry-over fix 2 (optional planted seed):** confirmed live — a fresh
  `make seed` on the isolated DB printed "skipping hand-planted
  stories/signals/alerts (set SEED_PLANTED=1 to load them)" and genuinely
  inserted 0 stories/signals/alerts.
- **`datetime.now()`/`utcnow()` in detection logic:** grepped
  `detection/src/detection/*.py` and `worker/src/worker/tasks/stories.py` —
  zero real calls; the only hits are documentation comments explaining it
  must never be called.
- **Concurrency/idempotency/merge/ethics tests:** re-ran
  `worker/tests/test_stories_tasks.py` and `detection/tests/test_ethics.py`
  myself against real Postgres/Redis in an isolated
  `COMPOSE_PROJECT_NAME=tremor-verify-e` project (ports 5438/6385) — all 7
  passed. Read the concurrency test's actual body: it is a genuine race (two
  real `assign_story.run()` calls via `asyncio.gather`/`to_thread` on two
  near-duplicate items), not a sham — and it asserts exactly one story
  results.
- **Evaluation numbers (the strongest check against fabrication):**
  independently re-ran `make eval-stories` myself with `EMBEDDER=bge-m3`
  from a clean enrichment pass over all 200 fixture items — got the *exact*
  same numbers the subagent reported: B-cubed full 48h P=0.365/R=0.940/F1=0.526,
  held-out second-24h P=0.129/R=1.000/F1=0.228; rumour story 85.1% share,
  signals `[fast_spread, new_claim, spike]`, time-to-first-signal 137.0 min;
  tension story 100.0% share, signals `[new_claim, spike]`,
  time-to-first-signal 111.0 min; 4 of 9 background stories with any
  signal. Exact reproduction from a from-scratch run makes fabrication very
  unlikely (the numbers are low-precision but genuinely computed, and the
  report discloses the weak precision plainly rather than hiding it).
- **Dockerfile/compose changes:** read both diffs — `COPY detection
  ./detection` in `api/Dockerfile` and `worker/Dockerfile` follows the exact
  existing pattern for `COPY enrichment ./enrichment`; `docker-compose.yml`'s
  new `worker-stories` service correctly consumes only the `stories` queue
  at `--concurrency=1`, matching the brief.
- **Full clean pipeline run (my own, not accepted on report):** in the
  isolated project — `make sources-sync && make ingest-fixtures` (144
  inserted, matching baseline) with both a default-queue and a
  `stories`-queue worker running, then `enrich_backfill` + `stories_backfill`
  for the 200 seeded items (seed.py never dispatches Celery tasks, by
  design) — final state: 344 `raw_items`, 344 `enrichments`, 344
  `story_items`, **0 items without a story**. 144 stories (1:1 with the
  live-ingested items — expected and documented: with `EMBEDDER=fake`,
  distinct items don't cluster), 0 signals (expected: no single-item story
  can cross any signal's minimum-count threshold with the fake embedder).

**What I could not rule out:** the security flag concerns something in the
subagent's raw tool-call transcript, which I did not read in full (doing so
would pull hundreds of thousands of tokens of tool noise into this session,
and the harness advises against it for background-agent output). Every
externally-checkable claim about the actual committed code, its tests, and
its results held up exactly under independent re-execution, and I found no
test-weakening, no contract drift, no wall-clock time in detection logic,
and no fabricated numbers. I am recording this flag plainly here and in the
final summary for the owner's awareness rather than silently dropping it,
precisely because I cannot fully rule out that something concerning
happened in the interaction itself even though the deliverable checks out.

**Additional corroboration, received after the above was written:** an
independent reviewer session (not the author, not spawned by me — Phase E's
own prompt allowed it one independent review before reporting back)
separately sent its own review of `phase-e-stories-signals` vs `main`
unprompted, describing the exact same `merge_stories`/`assign_story`
advisory-lock race that Phase E's report says it found and fixed as PE-004
— found independently, at the point before the fix (describing it as an
open recommendation, not yet fixed), and confirmed every other claim
(event-time correctness, concurrency, idempotency, the ethics test,
Dockerfile/CI completeness, the calibration-honesty story) with its own
fresh command runs. This is strong third-party evidence that Phase E's
account of its own process was accurate, not fabricated after the fact.

No contract change requests from Phase E (it kept the exact `StoryDetector`/
`SignalDetector` Protocol signatures and added keyword-only, defaulted
parameters that raise `ValueError` if omitted in real use, rather than
requesting a contract change for the timestamp/raw-text access both
detectors need — see `docs/DECISIONS.md` PE-002).

## Merges into `integration-wave2`

Merge order (fixed): E → A2.

- **E → integration-wave2** (clean, no conflicts). After merge: `uv sync
  --all-packages` was needed to pick up the new `detection` workspace member
  (routine after merging in a new package, not a defect) — once done,
  `make lint`/`make typecheck`/`make test` all clean, matching Phase E's
  isolated numbers exactly (237 passed/4 skipped, 32 web).
- **A2 → integration-wave2**: one real conflict, `docs/DECISIONS.md` (both
  phases appended their own marked section at the same point) — additive,
  resolved by keeping both in full. Every other shared file (`Makefile`,
  `.env.example`, `README.md`, `docs/CONTRACTS.md`) auto-merged cleanly by
  git (non-overlapping marked sections).
- **Two Alembic heads after both merges**, exactly as anticipated (both
  phases' migrations shared `down_revision=693eab4009cc`): re-pointed Phase
  A2's migration's `down_revision` to Phase E's `423c66eaf4b3` (the one
  mechanical edit this role may make itself), re-ran the full migration
  round trip (`downgrade -2` → `upgrade head`) on a fresh database, confirmed
  a single head (`1b51caa0b1be`) throughout.
- `make gen-api` re-run once after the final merge: no diff (Phase A2's own
  regeneration already matched; Phase E touches no API routes).
- Full re-verification after both merges, from a clean `docker compose
  down -v && up -d postgres redis && make migrate && make seed`: `make lint`/
  `make typecheck` clean; `make test` 272 passed/4 skipped (Python) + 32 web
  — exactly Wave-1-baseline(200) + Phase E's additions(37) + Phase A2's
  additions(35); web build clean; Playwright 13/13 passed on `SEED_PLANTED=1`
  data (Phase C/D's e2e suites, now pointed at `make seed-demo` by Phase E's
  carry-over fix 2); `docker compose build` verified via the same one-off,
  uncommitted CA-trust shim used in Wave 1/Wave 2 preflight (sandbox-only
  P0-008 limitation) — all three images (api, worker, web) build
  successfully on the fully-merged branch.

## Integration checks (post-merge, on fully-merged `integration-wave2`)

**Fixture + live-source pipeline, real end to end** (`EMBEDDER=fake`,
`TOXICITY_CLASSIFIER=fake` for a fast deterministic run — clustering-quality
numbers come from the separate `make eval-stories` real-embedder run, not
this check): from a clean stack, ran both Celery workers (default queue +
dedicated `stories` queue at concurrency 1), `make sources-sync` (30
sources), `make ingest-fixtures` (144 inserted, matching baseline),
**`make ingest-once-free`** (the new live free-source cycle — reproduced
live: Google News RSS 1+2+2 new items, YouTube RSS 14+14+15+15+0 across 5
channels, Reference: Factly 1 new row / Alt News+BOOM Live quiet / **PIB
403** reproduced, GDELT returned non-JSON this run — handled cleanly as 0
fetched/0 inserted, not a crash, confirming per-source error isolation),
then `enrich_backfill`/`stories_backfill` for the 200 seeded items (seed.py
deliberately never dispatches Celery tasks). Final state, queried directly:

| Check | Result |
|---|---|
| `raw_items` | 492 (200 seeded + 144 fixture + 148 real live-collected) |
| `enrichments` | 492 — every raw item enriched |
| `story_items` | 492 — **every enriched item belongs to exactly one story** |
| items without a story | **0** |
| `stories` | 292 (real clustering occurred on the live content — duplicate/near-duplicate real news picked up by multiple outlets landed in the same story, unlike the fixture-only run where distinct synthetic posts don't cluster under the fake embedder) |
| `signals` | 8 (real signals on real news stories) |
| `reference_articles` | 1 (the live Factly item) |
| reference-source rows in `raw_items` | **0** — isolation holds under real, not just fixture, traffic |

`make eval-stories` (`EMBEDDER=bge-m3`, re-run independently — see the Phase
E verdict above for the full comparison) reproduces Phase E's reported
numbers exactly; `eval/stories/report.md` reverted to the subagent's
committed version afterward (`git checkout HEAD --`) so my own re-run
doesn't overwrite the phase's deliverable with a new timestamp/UUID set.

**Dashboard against model-generated (non-planted) data:** loaded the built
dashboard against the pipeline state above (no `SEED_PLANTED`). Overview
correctly shows "Stories active (24h): 134", "Items collected (24h): 348",
and a hotspot map with real geocoded points across Gujarat. Opened a story
detail page for a real model-generated story (a live ABP Asmita YouTube-RSS
item about a Gujarat government honour, geocoded to Ahmedabad, 1 real
`fast_spread` signal at score 0.50) — confirmed it is genuinely
model-generated content, not fixture/planted data. Screenshots saved to
`docs/screenshots/wave2/` (`overview.png`, `map.png`, `story-detail.png`).
Separately, Phase C/D's own Playwright suite (13/13) was re-verified against
`SEED_PLANTED=1` data, as that suite's fixtures expect.

**Labelling:** `make label-sample NAME=wave2-check SIZE=50` →
`flagged_stratum_source=enrichments.inflammatory_score` (real score, not the
keyword fallback). Cross-referenced all 50 sampled item ids against
`raw_items`/`sources` — **zero** came from a `config.role=reference` source.
Deleted the generated sample file afterward (git-ignored, confirmed
untracked before deletion).

**Contracts and privacy:** `git diff main...integration-wave2 -- contracts/`
— exactly the one allowed line (`SourceType` += `gdelt`, `bluesky`), nothing
else. `.env` confirmed untracked (`git ls-files` has no `.env` entry); no
API key, app password or session string found committed anywhere in the
diff; `.env.example`'s new `BLUESKY_APP_PASSWORD`/etc. entries are empty
templates, as required.

---

# Wave 3 coordination

Tracks two parallel phase subagents (E2 Detection Tuning, F Verification
Agents), run from `prompts/phase-e2-detection-tuning.md` and
`prompts/phase-f-verification-agents.md`, each in its own branch and git
worktree, created from `main` (Wave 2 merged, commit `155bcc0`; Wave 3
prompt docs added on top at `7c65c9d`). Integration branch for this wave:
`integration-wave3` (Wave 1's `integration` and Wave 2's `integration-wave2`
are both already merged into `main` and stale). This file is updated by the
Wave 3 main agent as each phase progresses; it is not a phase-owned file.

## Preflight

Verified on `main` (commit `7c65c9d`, after a forced `git fetch` — a prior
wave's stale local `main` ref was exactly the kind of staleness this wave's
brief warned about, so fetched with `git fetch origin main:refs/remotes/origin/main --force` and checked out `origin/main` directly rather than trusting a plain `git fetch`):

| Check | Result |
|---|---|
| `make lint` | clean (ruff + oxlint) |
| `make typecheck` | clean (mypy, 161 files; tsc --strict) |
| `docker compose down -v && up -d postgres redis` → `make migrate && make seed` | clean; single Alembic head `1b51caa0b1be`; gazetteer 53, sources 7, raw_items 200, no planted stories (default `make seed` behavior since Phase E) |
| `make test` | 272 passed, 4 skipped (Python) + 32 passed (web) |
| `docker compose build` (api, worker, web) | verified via the same one-off, uncommitted CA-trust shim used in every prior wave (sandbox-only P0-008 TLS-interception limitation) — all three images built successfully; shim files and test images deleted immediately after, never committed |
| disk space | 31 GB free at start (above the 20 GB threshold), pruned stale build cache proactively anyway (10.45 GB reclaimed) before starting heavy Wave 3 work, given Wave 2's disk-full incident |

`main` is not broken. Proceeding.

## Status

| Phase | Branch | Worktree | Status | Fix rounds | Merged into `integration-wave3` |
|---|---|---|---|---|---|
| E2 — Detection Tuning | `phase-e2-detection-tuning` | `/home/user/tremor-phase-e2` | **PASS** | 0 | **yes** (`c1fc478`) |
| F — Verification Agents | `phase-f-verification-agents` | `/home/user/tremor-phase-f` | **PASS** | 1 | **yes** (`139fe95`, final merge) |

Merge order (fixed): E2 → F.

## Phase E2 — Detection Tuning: verdict PASS

Commit `72b3c9f` @ `phase-e2-detection-tuning` (pushed).

**Scope check:** `git diff main...phase-e2-detection-tuning --stat` — 20
files, all within owned paths (`detection/`, `eval/stories/`,
`fixtures/synthetic_eval_v2.jsonl` + `fixtures/generators/`,
`docs/DETECTION.md`, `.github/workflows/ci.yml`, the GDELT connector) or
shared files appended in a marked section (`Makefile`, `docs/DECISIONS.md`
PE2-001..006). `contracts/`, `api/`, `web/`, `agents/`, `docker-compose.yml`
diffs all confirmed empty; no migration added.

**v2 freeze order — the most important check for this phase:** verified the
freeze genuinely precedes tuning, not just from the report's claim.
`git log --format='%h %ad %s' --date=iso -- fixtures/synthetic_eval_v2.jsonl`
shows exactly one commit (`71b0d71`, 2026-12-28 04:50:29) ever touching that
file — it was never edited afterward. The tuning commit (`f9ecf4c`,
2026-12-28 05:08:48) is ~18 minutes later. `sha256sum
fixtures/synthetic_eval_v2.jsonl` on the live file
(`502cabe60f9ad4c9ce76737844d7163ba38d38b5515f58b2788281149a3594fd`) matches
what's recorded in both `docs/DECISIONS.md` and `eval/stories/README.md`
exactly.

**Re-verified myself**, in an isolated `COMPOSE_PROJECT_NAME=tremor-verify-e2`
project (ports 5440/6387), migrated and seeded from the
`phase-e2-detection-tuning` branch alone:

| Check | Result |
|---|---|
| `make lint` / `make typecheck` | clean (161 Python files; tsc --strict) |
| `make test` | 291 passed, 4 skipped (Python) + 32 web — exact match |
| Phase E guarantees | re-ran `worker/tests/test_stories_tasks.py` + `detection/tests/test_ethics.py` myself: concurrency, idempotency, merge-repoint, the new merge-cohesion test, and the identity-mention ethics test all pass; `grep -rn "datetime\.now()" detection/src/detection/*.py` — zero real calls, only docstring mentions |
| Spam-burst / distinct-author tests | re-ran `detection/tests/test_signals.py -k "spam or distinct_author"` myself — all 5 pass |
| CI runs `enrichment/tests` | confirmed in `.github/workflows/ci.yml`'s pytest and mypy steps |
| GDELT fix | re-ran `make gdelt-probe` myself twice (rate-limit respected, 5s apart) — got a real `ConnectError` then a real GDELT `429` with the connector's new, specific error message instead of a silent empty result; confirms the fix's stated purpose (surface GDELT's own error text) rather than just trusting the report |
| `make eval-stories` v1, real embedder + real toxicity | re-ran myself from scratch: **exact match** — full P=0.390/R=0.972/F1=0.557, held-out P=0.157/F1=0.272; rumour 93.6% share (`fast_spread`,`new_claim`,`spike`), tension 100% share (`new_claim`,`spike`); background 4/14 (28.6%) |
| `make eval-stories` v2 (held-out), real embedder + real toxicity | re-ran myself from scratch: **exact match** — full P=0.801/R=0.931/F1=0.861, held-out P=0.827/R=1.000/F1=0.906; 2/4 planted events detected (honest shortfall on the two hardest hard-positive rumours, matching the report exactly); spam burst **does** fire a signal (target missed, matching the report's own disclosure); background 27/31 (87.1%) |
| Full pipeline (fixtures + backfill) | `make sources-sync` (30 sources) → `make ingest-fixtures` (144 inserted, matching baseline) → both workers running → `enrich_backfill`/`stories_backfill` for the 200 seeded items → final: 344 raw_items, 344 enrichments, 344 story_items, **0 items without a story** (148 stories vs. the subagent's reported 150 — minor run-to-run clustering variance with the fake embedder, not a correctness issue) |

**On the missed targets:** two of four v2 targets were not met (all planted
events ≥70% share+signal: 2/4, not 4/4; background with any signal ≤10%:
87.1%, not ≤10%) and the spam burst fires a signal. This is **not** a FAIL
condition — the brief's own rule is "aim for them; report honestly whether
met... never tune on v2 to reach a target," and the freeze-order check above
confirms v2 genuinely was never used to pick a threshold. The report
diagnoses *why* precisely (a single global cosine threshold can't separate
hard rumour cases that paraphrase across languages from a mundane background
event that also organically grows, and the spam burst happens to share
alarmist phrasing with the planted toll-tax rumour — a v2 fixture content
bug, reproduced on the unmodified Phase-E baseline too, correctly left
unfixed per "never edit v2 after freezing") rather than hiding the shortfall
or quietly loosening the targets. This honest, diagnosed disclosure — and
the exact reproducibility of every number above — is itself strong evidence
against gaming the evaluation.

No contract change requests from Phase E2.

## Phase F — Verification Agents: verdict PASS (after 1 fix round)

Commit `d1e6564` @ `phase-f-verification-agents` (pushed).

**Scope check:** `git diff main...phase-f-verification-agents --stat` — 36
files, all within owned paths (`agents/`, `worker/src/worker/tasks/verify.py`,
`api/src/api/models/verification_run.py`, the migration, `eval/agents/`,
fixtures) or shared files appended in a marked `# --- Phase F ---` section.
One reviewed, accepted deviation: `Makefile`'s existing single-line
`typecheck` target was extended in place (`eval/agents` appended to the
mypy file list) rather than only a new block, since that target is one
continuous shell command — necessary, not a violation. `contracts/`,
`detection/`, `eval/stories/`, `.github/workflows/ci.yml`,
`fixtures/synthetic_items.jsonl`, `web/`, `worker/src/worker/tasks/stories.py`
diffs all confirmed empty.

**Re-verified myself**, in an isolated `COMPOSE_PROJECT_NAME=tremor-verify-f`
project (ports 5439/6386), migrated and seeded from the
`phase-f-verification-agents` branch alone:

| Check | Result |
|---|---|
| Migration round trip / `alembic heads` | single head `10be29a6504f`; `alembic check` reports no drift |
| `make lint` / `make typecheck` | clean (176 source files; tsc --strict) — needed `pnpm install` first, a fresh-worktree setup step, not a Phase F defect |
| `import litellm` isolation | confirmed: only `agents/src/agents/llm.py` and its own test; pinned exactly (`litellm==1.115.1`) |
| Author-hash isolation | confirmed: `grep -rn "author_handle_hash" agents/src/agents/*.py` finds it only in explanatory comments; read `load_context` directly — only extracts `item.text`, districts, counts |
| Risk score computed in code | confirmed: read `scoring.py` fully — deterministic weighted formula, LLM output feeds in only through named, validated fields (classification, verdict), never a raw score |
| Quote-substring check | confirmed: `_match_evidence_by_quote` requires a ≥12-char literal substring match, forces `unclear` otherwise |
| Injection / paired-identity / quote-reject / quote-accept tests | re-ran all 4 myself, independent of the subagent's report — all pass |
| `make eval-agents` reproduction | re-ran myself — **byte-identical** `eval/agents/report.md` output (not just matching numbers): planted rumour → alert/rumour/medium/0.483 (Anand Municipal Corp contradicts); planted tension → alert/tension/low/0.3225 (Rajkot Police supports); 3 backgrounds → dropped/0.21 each |
| Real end-to-end alert write | confirmed live, not just via the eval harness: `make verify-story ID=<rumour story>` → wrote a real 7-step reasoning trace + evidence to the existing alert row (same `alert_id`, update-in-place); re-ran immediately → correctly skipped (`"skipped": "interval"`) with the pending-alert count still exactly 1 and `verification_runs` still exactly 1 row |

**FAIL — one real, reproducible bug found** (not a flake, not a false
positive from my isolated-port setup): `uv run pytest ... make test` found
`worker/tests/test_verify_tasks.py::test_verify_story_is_locked_against_concurrent_runs`
genuinely fails outside the default Redis port. Root cause:
`worker/tests/test_verify_tasks.py` line 26 hardcodes
`REDIS_URL = "redis://localhost:6379/0"` instead of reading the environment
(the pattern every other test file in this repo uses, e.g.
`worker/tests/ingestion/conftest.py`'s `redis_url` fixture). In my isolated
verification project (`REDIS_URL` pointing at port 6386), the test's own
`Redis.from_url(REDIS_URL)` sets the lock key on port 6379, while
`verify_story.run()` correctly reads the real `REDIS_URL` env var and
connects to port 6386 — two different Redis instances, so the task never
sees the lock and runs the full verification instead of returning
`{"skipped": "locked"}`. This test happened to pass in the subagent's own
(default-port) environment and would also pass in CI (which also uses the
default port) — exactly the kind of hidden environment-coupling my isolated
per-phase verification practice (adopted since Wave 1) exists to catch.
Confirmed reproducible both as part of the full suite and in isolation
(`pytest worker/tests/test_verify_tasks.py::test_verify_story_is_locked_against_concurrent_runs`
alone, same failure). The underlying lock *mechanism* itself
(`_acquire_lock`/`_release_lock` in `worker/src/worker/tasks/verify.py`) is
correct — this is a test-only bug, not a feature bug — but per the standing
rule ("never weaken a test; fix the cause"), it needs a real fix, not an
exception.

Same hygiene issue, same fix round (not yet causing a wrong result since
each file is internally self-consistent, but worth closing for portability):
`agents/tests/test_llm.py` line 13 and `agents/tests/test_evidence.py` line
19 also hardcode `redis://localhost:6379/0` /
`postgresql+asyncpg://tremor_app:tremor_app_dev_pw@localhost:5432/tremor`
instead of reading `REDIS_URL`/`DATABASE_URL` from the environment.

**Fix sent to the Phase F subagent:** "Fix only these items: (1)
`worker/tests/test_verify_tasks.py` line 26 — read `REDIS_URL` from the
environment (e.g. `os.environ.get(\"REDIS_URL\", \"redis://localhost:6379/0\")`)
instead of hardcoding it, so the test's manual lock-set and the real task
connect to the same Redis in every environment, not just the default port.
(2) Same fix for the hardcoded `REDIS_URL` in `agents/tests/test_llm.py`
line 13 and the hardcoded `DATABASE_URL` in `agents/tests/test_evidence.py`
line 19. Do not change anything else. Re-run the checks and report in your
Output Format."

**Fix round 1 result: PASS.** Commit `ad5f9ad` @ `phase-f-verification-agents`
(pushed). Diff reviewed: exactly the three requested lines changed (each to
`os.environ.get("REDIS_URL"/"DATABASE_URL", <same default>)`), nothing else
touched. Re-verified myself, not just accepted: fresh isolated
`tremor-verify-f` project (ports 5439/6386) — migrate, seed,
`test_verify_story_is_locked_against_concurrent_runs` run alone (**passes**,
was failing before), full suite re-run (314 passed, 4 skipped — identical
count to before the fix, confirming no regression), `make lint`/
`make typecheck` clean. Phase F is **PASS**.

## Merges into `integration-wave3`

Merge order (fixed): E2 → F.

- **E2 → integration-wave3** (clean, no conflicts). After merge: single
  Alembic head (E2 added none); `make lint`/`make typecheck`/`make test`
  all clean, 291 passed/4 skipped (Python) + 32 web — exactly matching
  Phase E2's own isolated numbers.
- **F → integration-wave3**: two real conflicts, `Makefile` and
  `docs/DECISIONS.md` (both phases appended their own marked section at the
  same point) — additive, resolved by keeping both in full. Every other
  file (`.env.example`, `README.md`, `agents/pyproject.toml`,
  `worker/pyproject.toml`, `worker/src/worker/app.py`,
  `docker-compose.yml`, `docs/CONTRACTS.md`, `docs/ARCHITECTURE.md`,
  `uv.lock`) auto-merged cleanly (non-overlapping marked sections/new
  files).
- **Migration:** only one exists across both phases (F's `10be29a6504f`,
  E2 added none) — no `down_revision` re-point needed. Confirmed a single
  head (`10be29a6504f`) after the merge.
- **No OpenAPI change:** `git diff main...integration-wave3 -- api/src/api/schemas/ api/src/api/routers/ api/openapi.json web/src/api/schema.d.ts`
  is empty — neither phase added or changed an API route (Phase F's new
  `verification_runs` table has no endpoint yet, by design — that's
  Phase G's job per its own report). `make gen-api` was not needed.
- Full re-verification after both merges, from a clean `docker compose
  down -v && up -d postgres redis && make migrate && make seed`:
  `make lint`/`make typecheck` clean; `make test` **333 passed, 4 skipped**
  (Python) + 32 web — exactly 272 (Wave 2 baseline) + 19 (E2's net
  additions) + 42 (F's net additions); web build clean;
  `docker compose build` verified via the same one-off, uncommitted
  CA-trust shim used throughout (sandbox-only P0-008 limitation) — all
  three images (api, worker, web) build successfully, including the new
  `agents` dependencies (litellm, LangGraph, openai client etc.).

## Integration checks (post-merge, on fully-merged `integration-wave3`)

**Full pipeline, posts to alerts, real end to end** (`VERIFY_ON_SIGNAL=true`,
`LLM=fake` scripted, real `bge-m3` embedder + real toxicity model — clustering
with the fake embedder doesn't preserve semantic similarity, so a meaningful
check of this wave's new wiring needs the real model): from a clean stack,
ran all three workers (default, `stories`, `verify` queues), loaded
`fixtures/reference_articles_synthetic.jsonl` + ran
`embed_references_backfill` (6 articles embedded), `make sources-sync` (30
sources) + `make ingest-fixtures` (144 inserted, matching baseline), then
`enrich_backfill`/`stories_backfill` with the real embedder for the 200
seeded items. Result: **344 raw_items → 344 enrichments → 344 story_items,
0 items without a story**; real clustering correctly grouped the planted
rumour narrative into one 78-item story (Bharuch/Anand water contamination)
and the planted tension narrative into one 23-item story (Rajkot market
dispute) — confirmed by reading their titles and item counts directly, not
assumed.

**Signals and automatic verification:** `detect_signals` on the rumour story
fired `fast_spread` (escalation 0.1667) — below `VERIFY_THRESHOLD`'s default
0.6, so `verify_story` correctly was **not** auto-dispatched for this
particular live run (a real, honest outcome of the E2-tuned detector on this
data, not a bug — confirmed by reading the dispatch code's threshold check
directly). To exercise the full downstream path as the brief requires,
called `verify_story` directly for both stories: rumour → **real alert**
created (risk 0.4417, medium, rumour — Anand Municipal Corporation Press
Desk genuinely marked **contradicts**); tension → **dropped** (risk 0.1225,
below `ALERT_MIN_RISK`). Both are real, substantively different model
outcomes, not identical/canned results. Confirmed exactly **1 pending
alert** and **2 `verification_runs`** rows (one per outcome) in the
database. **Re-ran `verify_story` on the rumour story a second time:
correctly skipped** (`"skipped": "interval"`) — no duplicate alert, no
second `verification_runs` row.

**Dashboard:** opened the auto-created alert's detail page in a real
browser against the real API — confirmed it renders the full 7-step agent
reasoning timeline (load_context → triage → plan_queries → gather_evidence
→ fact_check → score → decide) and the evidence list with the correct
per-item verdicts (`CONTRADICTS` on the Anand Municipal Corporation item,
`UNCLEAR` on the rest). Screenshot saved to
`docs/screenshots/wave3/alert-detail-auto-created.png`. Separately,
re-seeded with `SEED_PLANTED=1` and re-ran Phase C/D's full Playwright
suite: **13/13 passed**.

**Labelling and privacy:** `make label-sample NAME=wave3-check SIZE=50` →
`flagged_stratum_source=enrichments.inflammatory_score` (real score);
cross-referenced all 50 sampled ids against `reference`-role sources —
**zero** matches. `git diff main...integration-wave3 -- contracts/` —
empty (neither E2 nor F touched it). `.env` confirmed untracked. Scanned
the whole diff for secret-shaped strings and suspicious filenames — none
found.

**Not run:** real-model agent evaluation (no local Ollama or provider key
reachable in this sandbox — same as Phase F's own report; the exact command
is listed under "Needs your action" in the final summary).
