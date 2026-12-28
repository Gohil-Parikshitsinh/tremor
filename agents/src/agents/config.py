"""Settings for the verification agents.

Deliberately its own `Settings` (not imported from `api`/`worker`/`detection`),
the same pattern every other package in this repo uses (see
`enrichment.config`, `detection.config`) so `agents` has no dependency on any
of them. Every threshold/weight the graph uses is here, as config, not
hard-coded in `agents/src/agents/graph.py` or `agents/src/agents/scoring.py` —
see docs/AGENTS.md for what each one does and how the score formula uses them.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

LLMKind = Literal["fake", "real"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+asyncpg://tremor_app:tremor_app_dev_pw@localhost:5432/tremor"
    redis_url: str = "redis://localhost:6379/0"

    # --- LLM layer (agents.llm.LiteLLMClient) ---
    # Tests and CI must always use LLM=fake (agents.llm.ScriptedLLMClient,
    # driven by fixtures/llm_scripts/); only a worker process serving real
    # traffic should set LLM=real.
    llm: LLMKind = "fake"
    # LiteLLM model string. Defaults to a local Ollama model so a real run
    # costs nothing by default; see docs/AGENTS.md "how to switch models".
    llm_provider_model: str = "ollama/llama3.1"
    # Comma-separated LiteLLM model strings, tried in order on error, timeout
    # or rate limit after llm_provider_model itself fails.
    llm_fallback_models: str = ""
    llm_timeout_s: float = 30.0
    llm_max_tokens: int = 1024
    # Enforced via Redis (fixed 60s window) across every worker process, not
    # just this one — see agents.llm._RedisRateLimiter.
    llm_max_calls_per_minute: int = 20
    # Total USD spend per UTC day across every worker; 0 means no paid calls
    # are ever allowed (LLM=fake or a free local model only). Tracked in
    # Redis (tremor:llm-daily-cost:<date>) via LiteLLM's own cost tracking.
    llm_daily_budget_usd: float = 0.0
    llm_script_path: str = "fixtures/llm_scripts/default_fake.json"

    # --- Evidence search (agents.evidence.ReferenceEvidenceSearch) ---
    evidence_fts_candidates: int = 20
    evidence_vector_candidates: int = 20
    # Reciprocal Rank Fusion constant (standard default; de-emphasizes exact
    # rank in favour of appearing near the top of *either* ranking).
    evidence_rrf_k: int = 60

    # --- The verification graph (agents.graph) ---
    agent_max_items: int = 12
    agent_max_evidence: int = 6
    agent_max_queries: int = 3
    # Calibrated against `make seed-demo`'s two single-signal planted
    # stories (see docs/DECISIONS.md PF-003): a lone `spike`/
    # `provocative_language` signal (detection.escalation's own weights cap
    # a single signal type well under 1.0) combined with a genuine
    # fact-check contradiction or support still produces a risk_score in the
    # 0.32-0.48 range, not >= 0.5 — 0.3 is the highest threshold that still
    # alerts on both while keeping unverified background chatter (~0.21,
    # no escalation/signals at all) below it.
    alert_min_risk: float = 0.3
    # Below this score, a story whose LLM layer failed entirely still gets no
    # alert (just an `error` verification_runs row) — see "Fail safe".
    agent_failsafe_escalation: float = 0.8

    # --- worker.tasks.verify_story ---
    verify_min_interval_minutes: float = 30.0
    verify_resend_delta: float = 0.15


@lru_cache
def get_settings() -> Settings:
    return Settings()
