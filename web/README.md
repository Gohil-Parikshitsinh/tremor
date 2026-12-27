# web

Tremor's dashboard: React 19 + TypeScript (strict) + Vite + TanStack Query +
Tailwind. Phase 0 ships one page (`src/pages/Dashboard.tsx`) that calls
`/health` and lists alerts from the live API; Phase C replaces it with the
real map/alert-triage UI.

Run via `make up` from the repo root, or standalone:

```bash
pnpm install
pnpm run gen-api  # regenerates src/api/schema.d.ts from ../api/openapi.json
pnpm dev
```

`src/api/client.ts` is an `openapi-fetch` client typed against the generated
schema — see `docs/CONTRACTS.md` at the repo root for every endpoint it can
call.
