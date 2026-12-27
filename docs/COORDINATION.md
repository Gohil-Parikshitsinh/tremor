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
| A — Ingestion | `phase-a-ingestion` | `/home/user/tremor-phase-a` | running | 0 | no |
| B — Enrichment | `phase-b-enrichment` | `/home/user/tremor-phase-b` | running | 0 | no |
| C — Dashboard | `phase-c-dashboard` | `/home/user/tremor-phase-c` | **PASS** | 0 | no (pending merge order) |
| D — Labelling | `phase-d-labelling` | `/home/user/tremor-phase-d` | running | 0 | no |

Merge order (fixed): A → B → D → C.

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

## Open issues

(none yet)

## Contract change requests

(none yet)
