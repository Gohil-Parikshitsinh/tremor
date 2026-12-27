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
| A — Ingestion | `phase-a-ingestion` | `/home/user/tremor-phase-a` | pending | 0 | no |
| B — Enrichment | `phase-b-enrichment` | `/home/user/tremor-phase-b` | pending | 0 | no |
| C — Dashboard | `phase-c-dashboard` | `/home/user/tremor-phase-c` | pending | 0 | no |
| D — Labelling | `phase-d-labelling` | `/home/user/tremor-phase-d` | pending | 0 | no |

Merge order (fixed): A → B → D → C.

## Open issues

(none yet)

## Contract change requests

(none yet)
