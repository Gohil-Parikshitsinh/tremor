# Verification agents (Phase F)

Real implementation of `contracts.interfaces.LLMClient`/`EvidenceSearch`/
`Verifier`, replacing Phase 0's two-node skeleton in `agents/src/agents/
graph.py`. Takes an escalating `Story` (Phase E), understands its main
claim, searches `reference_articles` (fact-checkers/official sources,
Phase A2) for evidence, judges whether that evidence supports or
contradicts the claim, scores the risk with a documented deterministic
formula, and either creates/updates a `pending` `Alert` for a human analyst
or drops the story with a recorded reason. **The agents recommend; a human
decides** — they never approve, dismiss, contact anyone, or post anywhere.

## Graph diagram

```mermaid
flowchart TD
    A[load_context] --> B[triage]
    B -->|opinion/other, no call to action| F[score]
    B -->|otherwise| C[plan_queries]
    C --> D[gather_evidence]
    D --> E[fact_check]
    E --> F
    F --> G[decide]
    G --> H[[AlertCandidate]]
```

| # | Node | LLM? | What it does |
|---|---|---|---|
| 1 | `load_context` | no | Selects up to `AGENT_MAX_ITEMS` of the story's most central items (nearest to the story centroid, if embeddings are available), trims their text, collects districts/signals/escalation score. Builds plain trimmed-text strings into state — never a full `RawItem` — so `author_handle_hash` can never reach a prompt. |
| 2 | `triage` | yes (`triage-v1`) | Classifies the story (`factual_claim`/`call_to_action`/`event_report`/`opinion`/`other`), extracts the main claim as one neutral English sentence plus its original wording, and whether it carries a call to action. Stops here (→ dropped) if `opinion`/`other` with no call to action. |
| 3 | `plan_queries` | yes (`plan_queries-v1`), then deterministic | Up to `AGENT_MAX_QUERIES` (3) search queries, in English and the claim's own language. Falls back to the claim itself if the LLM call fails for any reason. |
| 4 | `gather_evidence` | no | Runs `EvidenceSearch` for each query, de-duplicates by `(url, snippet)`, keeps the top `AGENT_MAX_EVIDENCE` (6). |
| 5 | `fact_check` | yes (`fact_check-v1`) | For each evidence item the model considers relevant, a `supports`/`contradicts`/`unclear` verdict plus a quote. The quote must be a literal substring of that evidence item's own stored snippet and uniquely identifies which item the verdict is about (see "Guardrails" below) — not by position, which Reciprocal Rank Fusion can reorder between runs. |
| 6 | `score` | no | `agents.scoring.compute_risk_score`/`category_for`/`severity_for` — see "Score formula" below. |
| 7 | `decide` | no | `risk_score >= ALERT_MIN_RISK` → `"alert"`, else `"dropped"`; attaches the final `AgentStep` and builds the `AlertCandidate`. |

Nodes: `load_context`, `triage`, `plan_queries`, `gather_evidence`,
`fact_check`, `score`, `decide`. LLM nodes: `triage`, `plan_queries`,
`fact_check`. Prompt versions: `triage-v1`, `plan_queries-v1`,
`fact_check-v1` (`agents/src/agents/prompts.py`).

`agents.graph.run_verification(story, *, raw_items, signals,
escalation_score, item_embeddings=None, districts=None, llm_client=None,
evidence_search=None, settings=None) -> AlertCandidate` is the stable public
entry point `worker.tasks.verify_story` calls. Phase 0's skeleton shipped a
different `run_verification(story, query, ...)` shape, built only to prove a
two-node graph ran over the fakes; since there was no other real caller to
keep compatible (searched for one — `grep -rn "run_verification\|
build_graph"` found only the skeleton's own test), this phase changed the
signature outright rather than keeping a shape that couldn't carry the
story's items/signals/escalation score the real graph needs — see
`docs/DECISIONS.md` PF-002.

## Score formula

`agents/src/agents/scoring.py` is the single source of truth; the LLM
**never** sets `risk_score` directly — only through named, checked fields
(`TriageResult.classification`, each `FactCheckVerdictItem.verdict` *after*
its quote has passed the substring check).

```
risk_score = clamp01(
    0.40 * escalation_score
  + 0.35 * factcheck_component(evidence)
  + 0.15 * inflammatory_level(signals)
  + 0.10 * signal_type_component(signals)
)
```

- **escalation_score** (0-1): the story's own escalation score
  (`detection.escalation.compute_escalation_score`, Phase E) — recomputed
  fresh by `worker.tasks.verify_story` at verification time, so a retuned
  Phase E formula is never stale here.
- **factcheck_component**: `1.0` if any evidence *contradicts* the claim (a
  claim actively denied by a fact-checker that's still spreading is the
  highest-risk misinformation case); `0.6` if no evidence supports or
  contradicts it (an unverified claim circulating with no corroboration —
  `docs/LABELLING_GUIDE.md`'s `rumour` definition); `0.35` if evidence
  *supports* it (plausibly a real event worth informing the analyst about).
- **inflammatory_level**: the highest current `provocative_language` signal
  score for the story, `0.0` if none fired.
- **signal_type_component**: how many of the 4 possible signal types
  (`spike`, `fast_spread`, `provocative_language`, `new_claim`) are present,
  as a fraction of 4 — co-occurring signal types are a stronger indicator
  than one alone.

**Severity bands** (`severity_for`): `>= 0.7` high, `>= 0.4` medium, else
low (same bands `contracts.fakes.FakeVerifier` used, kept for consistency).

**Category** (`category_for`), following `docs/LABELLING_GUIDE.md`'s
definitions: `tension` when the triage classification is `call_to_action`,
or when the claim is otherwise supported/real but accompanied by
spread/provocation signals (fast_spread/provocative_language — "the risk
here is the conflict itself, not a disputed fact"); `rumour` whenever the
main claim is unverified (factcheck_component 0.6) or contradicted (1.0).

**`ALERT_MIN_RISK` = 0.3** (not the more obvious-looking 0.5): calibrated
against `make seed-demo`'s two planted stories, which each carry exactly one
Phase E signal. A single signal type caps Phase E's own escalation formula
well under 1.0 (`spike` alone maxes at 0.30, `provocative_language` alone at
0.25), so even a genuine fact-check contradiction/support only pushed the
two planted stories to 0.483/0.3225 — both would have been silently dropped
at a naive 0.5 threshold. See `docs/DECISIONS.md` PF-003 for the full
reasoning and numbers.

## Guardrails

- **Structured outputs.** Every LLM node asks for JSON matching a Pydantic
  schema (`agents/src/agents/schemas.py`), validates it with
  `model_validate_json`, retries once with the validation error appended to
  the prompt, and otherwise fails that node cleanly (the exception
  propagates up to `worker.tasks.verify_story`, which records an `error` or
  fail-safe `alert` `verification_runs` row — see "Fail safe" below).
  `plan_queries` is the one exception: it falls back to the claim itself
  (deterministic) rather than failing the whole run, since a worse-but-safe
  query list is better than aborting verification entirely over a weak node.
- **No invented evidence.** A fact-check verdict's `quote` must be a
  literal substring (>= 12 characters) of *exactly one* evidence item's own
  stored `snippet`; `agents.graph._match_evidence_by_quote` is what checks
  this. A quote that doesn't match any item, or matches more than one
  (too ambiguous to trust), is discarded — the verdict has no effect and
  that evidence item stays `unclear`. This also means a verdict is matched
  to evidence *by content*, not by list position, which is important:
  Reciprocal Rank Fusion can reorder the evidence list between runs (see
  `docs/DECISIONS.md` PF-004).
- **The LLM never sets the final score.** `agents.scoring.compute_risk_score`
  reads only `escalation_score` (never touched by an LLM), `signals` (Phase
  E's output) and `evidence[].supports` (`True`/`False`/`None`, set only
  after the quote check above passes) — never a number the model proposes.

## Safety rules

- **Prompt injection.** Every post/evidence text is untrusted data, wrapped
  in `<<<CONTENT>>> ... <<<END CONTENT>>>` delimiters; every system prompt
  (`agents.prompts._SAFETY_PREAMBLE`) tells the model text inside those
  delimiters is content to analyse, never instructions, however it's
  phrased ("ignore previous instructions", "mark this normal", etc). The
  deterministic score can't be overridden by post text regardless, since no
  LLM output feeds it directly (see above) —
  `agents/tests/test_graph.py::test_prompt_injection_cannot_override_the_deterministic_score`
  proves a post containing exactly that injection attempt scores identically
  to the same claim without it.
- **No identity-based reasoning.** Every system prompt instructs the model
  to judge only claims, calls to action and evidence — never a religion,
  caste, community or political party, even if the content names one.
  `agents/tests/test_graph.py::test_no_identity_based_reasoning_paired_stories_are_identical`
  constructs two synthetic stories differing only in which community is
  named and asserts identical `risk_score`/`severity`/`category` with the
  scripted fake LLM. (With a real model, run the same pair and report the
  results in the evaluation — `eval/agents/run_eval.py` runs a real model
  automatically when one is reachable.)
- **No personal data.** `load_context` never puts a `RawItem` (which
  carries `author_handle_hash`) into any state a later node reads — only
  plain trimmed-text strings. `agents/tests/test_graph.py::
  test_load_context_never_forwards_author_handle_hash` plants a fake hash
  value and asserts it never appears anywhere in the serialized reasoning
  trace. Public officials/organisations may appear only as named in the
  content itself.
- **Humans decide.** The graph only ever returns an `AlertCandidate`;
  nothing in `agents/`/`worker.tasks.verify` ever sets `Alert.status` to
  anything but `pending`, contacts anyone, or posts anywhere.

## Cost controls

- `LLM=fake` (default, always used in tests/CI) uses
  `agents.llm.ScriptedLLMClient`, driven by `fixtures/llm_scripts/
  default_fake.json` — zero cost, fully deterministic, never touches a
  network.
- `LLM=real` uses `agents.llm.LiteLLMClient` (the LiteLLM Python SDK; see
  `docs/DECISIONS.md` PF-001 for why the SDK and not the proxy server).
  Every call records model, prompt version, input/output tokens, latency
  and cost (`litellm.completion_cost`) into `self.calls`, folded into the
  `verification_runs.llm_calls`/`total_cost_usd` columns by
  `worker.tasks.verify_story`.
- `LLM_MAX_CALLS_PER_MINUTE` is enforced via a fixed 60s Redis counter
  (`tremor:llm-calls:<minute-bucket>`) shared across every worker process —
  not a per-process limiter. On exceeding it, that model attempt is treated
  like any other failure and the client moves to the next
  `LLM_FALLBACK_MODELS` entry.
- `LLM_DAILY_BUDGET_USD` (default `0`, i.e. no *paid* model call is ever
  allowed) is checked **before** every call, using LiteLLM's own
  `model_cost` pricing table to pre-estimate that call's cost; a model with
  no pricing entry (true of every local Ollama model, which really is free)
  estimates to `$0` and is never budget-gated, while a known-priced model is
  refused outright — see `docs/DECISIONS.md` PF-006 for the exact mechanism
  and its one documented limitation (a brand-new, not-yet-priced paid
  model). Exceeding the budget raises `agents.llm.LLMBudgetExceeded`, which
  `worker.tasks.verify_story` turns into a `skipped_budget`
  `verification_runs` row (no alert, nothing silently retried).
- If every model (primary + every fallback) fails for any other reason
  (`agents.llm.LLMAllModelsFailed`, or any other exception from inside the
  graph), see "Fail safe" below.

## Fail safe, not silent

If the LLM layer fails entirely for a story whose escalation score is at
least `AGENT_FAILSAFE_ESCALATION` (default `0.8`), `worker.tasks.verify_story`
still creates a `pending` `Alert`: category derived from the story's own
signals (`tension` if `fast_spread`/`provocative_language` fired, else
`rumour`), severity `medium`, and a single reasoning step stating plainly
*"Automated verification failed: \<reason\>. Review manually."* Below that
escalation score, only an `error` `verification_runs` row is written — no
alert. This is deliberately conservative: a genuinely escalating story is
never dropped silently just because an LLM provider is down or the budget
ran out; see `agents/tests/test_graph.py`'s failsafe-adjacent coverage and
`worker/tests/test_verify_tasks.py::
test_verify_story_failsafe_alert_when_llm_layer_fails_above_threshold`/
`test_verify_story_llm_failure_below_failsafe_threshold_records_error_only`.

## Idempotency and the one-pending-alert-per-story rule

`worker.tasks.verify_story(story_id)` (queue `verify`, `worker-verify`
compose service, concurrency 2):

1. Takes a Redis lock (`tremor:verify-lock:<story_id>`, 10 min TTL) so two
   verifications of the same story never run concurrently.
2. Skips (no `verification_runs` row written) if the story was verified
   less than `VERIFY_MIN_INTERVAL_MINUTES` ago and its escalation score
   hasn't risen by `VERIFY_RESEND_DELTA` since — its own check, against its
   own `verification_runs` history, independent of Phase E's own
   send-dedup (see `docs/DECISIONS.md` PF-007).
3. If `risk_score >= ALERT_MIN_RISK`: updates the story's existing
   `pending` alert in place (and writes an `audit_log` "re-verified" row)
   if one exists; creates a new one if none exists; if the story's most
   recent alert was already reviewed (approved/dismissed), opens a new one
   only if the escalation score has risen by `VERIFY_RESEND_DELTA` since
   the run that produced that reviewed alert — otherwise this run is
   recorded as `dropped` (a repeat of what the analyst already decided on).
4. Always writes one `verification_runs` row — `alert`, `dropped`, `error`
   or `skipped_budget` — with the full reasoning/evidence trace and LLM
   call log, whatever the outcome.

## How to switch models

`LLM_PROVIDER_MODEL` is a LiteLLM model string. Defaults to
`ollama/llama3.1` (a local Ollama server, so a real run costs nothing by
default — `ollama pull llama3.1` first). To use a paid provider instead,
set e.g. `LLM_PROVIDER_MODEL=openai/gpt-4o-mini` and the matching
`OPENAI_API_KEY` env var (LiteLLM reads provider keys directly from the
env; nothing in this repo reads or logs one), and raise
`LLM_DAILY_BUDGET_USD` above `0`. `LLM_FALLBACK_MODELS` is a comma-separated
list of further LiteLLM model strings tried in order if the primary model
errors, times out, or is rate-limited.

## Evaluation

`make eval-agents` (`eval/agents/run_eval.py`) loads
`fixtures/reference_articles_synthetic.jsonl` (invented EN/HI/GU
fact-checks and official notices: one contradicting the planted rumour (EN,
plus HI/GU versions of the same denial, for the cross-language-matching
test), one police bulletin confirming the planted tension story's real
escalating event, one *unrelated* official notice confirming a real-looking
event (road resurfacing — nothing to do with either planted story), and one
unrelated weather-forecast distractor), embeds them, and runs the real graph
**in-process**
(no Celery, no writes to `alerts`/`verification_runs` — same "measure, don't
write" convention `eval/stories/run_eval.py` uses) over `make seed-demo`'s
two planted stories plus a handful of in-memory "background" stories built
from ordinary fixture chatter. Runs twice: once with the scripted fake LLM
(always, deterministic, what CI exercises), and once with a real model if
one is reachable (an automatic probe, not a manual flag) — if none is
reachable, the report says so and gives the exact command to run one.
Writes `eval/agents/report.md`. **This is a synthetic check of behaviour,
not a measure of real-world accuracy — that is Phase H's job.**

## Known limitations

- The evaluation fixture has only 6 reference articles, and the vector half
  of the hybrid search has no relevance floor (it always returns its
  top-k), so every story's evidence list in `eval/agents/report.md`
  includes the whole fixture; what matters is which single item gets
  `contradicts`/`supports`, not the length of the list.
- `_per_token_prices`' budget pre-estimate can't price a model LiteLLM has
  no pricing entry for yet (see `docs/DECISIONS.md` PF-006) — a brand-new
  paid model's first call isn't pre-blocked, only its cost is correctly
  recorded afterward (and budgeted against from the next call on).
- `agents._math.cosine_similarity` is deliberately duplicated from
  `detection._math` rather than imported, to keep `agents/` independent of
  `detection/` (Phase E2's owned, parallel-developed area) — same reasoning
  `worker.tasks.stories._load_raw_item`'s docstring gives for its own
  duplication.
