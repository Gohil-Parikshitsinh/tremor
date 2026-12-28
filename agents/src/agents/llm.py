"""Real `LLMClient`: the LiteLLM Python SDK (no proxy server), plus the
scripted fake used everywhere else (tests, CI, `make eval-agents`'s default
run).

**This is the only module in this repo that imports `litellm`** — see
docs/AGENTS.md and docs/DECISIONS.md PF-001; `grep -rn "import litellm"` over
the repo must find only this file.

Every call (successful or not) is recorded (`LLMCallRecord`: model, prompt
version, input/output tokens, latency, cost) so a caller can fold `self.calls`
and `self.total_cost_usd` into a `verification_runs` row after the graph
finishes. API keys are never read, stored or logged here — `litellm` reads
them directly from the provider-specific env vars its own docs name
(`OPENAI_API_KEY`, etc); nothing in this module touches that value.
"""

from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

from redis.asyncio import Redis

from agents.config import Settings, get_settings

logger = logging.getLogger(__name__)


class LLMBudgetExceeded(RuntimeError):
    """`LLM_DAILY_BUDGET_USD` would be exceeded by this call; refused before calling."""


class LLMAllModelsFailed(RuntimeError):
    """`llm_provider_model` and every `llm_fallback_models` entry all failed."""


@dataclass
class LLMCallRecord:
    model: str
    prompt_version: str
    input_tokens: int
    output_tokens: int
    latency_ms: float
    cost_usd: float
    ok: bool
    error: str | None = None
    timestamp: str = field(default_factory=lambda: datetime.now(UTC).isoformat())

    def to_dict(self) -> dict[str, Any]:
        return {
            "model": self.model,
            "prompt_version": self.prompt_version,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "latency_ms": round(self.latency_ms, 1),
            "cost_usd": round(self.cost_usd, 6),
            "ok": self.ok,
            "error": self.error,
            "timestamp": self.timestamp,
        }


@runtime_checkable
class AgentLLMClient(Protocol):
    """What `agents.graph`'s nodes actually depend on: `contracts.interfaces.
    LLMClient`'s `complete`, plus the call log every concrete implementation
    here keeps (not part of that Protocol, which only promises the minimal
    chat-completion shape every later phase could implement)."""

    calls: list[LLMCallRecord]
    total_cost_usd: float

    async def complete(
        self,
        prompt: str,
        *,
        system: str | None = None,
        temperature: float = 0.0,
        prompt_version: str | None = None,
    ) -> str: ...


class _RedisRateLimiter:
    """Fixed 60s window call counter, shared via Redis across every worker
    process — `LLM_MAX_CALLS_PER_MINUTE` is a system-wide ceiling, not a
    per-process one."""

    def __init__(self, redis_url: str, max_calls_per_minute: int) -> None:
        self._redis_url = redis_url
        self._max = max_calls_per_minute

    async def allow(self) -> bool:
        if self._max <= 0:
            return True  # 0 or negative disables the limiter (unlimited calls)
        redis = Redis.from_url(self._redis_url)
        try:
            bucket = int(time.time() // 60)
            key = f"tremor:llm-calls:{bucket}"
            count = await redis.incr(key)
            if count == 1:
                await redis.expire(key, 120)
            return count <= self._max
        finally:
            await redis.aclose()


def _estimate_token_count(text: str) -> int:
    # Deliberately crude (chars/4): only used to pre-estimate a call's cost
    # *before* the provider returns real usage numbers, for the budget gate
    # below. The gate re-checks against the real cost after every call.
    return max(1, len(text) // 4)


def _per_token_prices(model: str) -> tuple[float, float]:
    """`(input_cost_per_token, output_cost_per_token)` from LiteLLM's own
    pricing table; `(0.0, 0.0)` for a model LiteLLM has no pricing entry for
    (e.g. a local Ollama model, which genuinely is free) — see docs/AGENTS.md
    "Cost controls" for why this is a documented, deliberate approximation,
    not a bug: it means a *newly-added* paid model with no pricing data can't
    be pre-estimated (the gate still re-checks with the real cost right
    after that first call, so spend never silently exceeds budget for long)."""
    import litellm

    entry = litellm.model_cost.get(model, {})
    return float(entry.get("input_cost_per_token", 0.0)), float(
        entry.get("output_cost_per_token", 0.0)
    )


class _RedisBudget:
    """Daily (UTC) USD spend ceiling, shared via Redis across every worker process."""

    def __init__(self, redis_url: str, daily_budget_usd: float) -> None:
        self._redis_url = redis_url
        self._budget = daily_budget_usd

    def _key(self) -> str:
        return f"tremor:llm-daily-cost:{datetime.now(UTC).date().isoformat()}"

    async def spent_today(self) -> float:
        redis = Redis.from_url(self._redis_url)
        try:
            raw = await redis.get(self._key())
            return float(raw) if raw is not None else 0.0
        finally:
            await redis.aclose()

    async def allows(self, estimated_cost: float) -> bool:
        if estimated_cost <= 0.0:
            return True  # a free (or unpriced) model is never budget-gated
        spent = await self.spent_today()
        return (spent + estimated_cost) <= self._budget

    async def record_spend(self, cost: float) -> None:
        if cost <= 0:
            return
        redis = Redis.from_url(self._redis_url)
        try:
            key = self._key()
            existed = bool(await redis.exists(key))
            await redis.incrbyfloat(key, cost)
            if not existed:
                await redis.expire(key, 60 * 60 * 36)  # a little over one day
        finally:
            await redis.aclose()


class LiteLLMClient:
    """Real `AgentLLMClient`, backed by `litellm.acompletion`.

    Settings: `LLM_PROVIDER_MODEL` (LiteLLM model string, e.g. `ollama/llama3.1`
    or `openai/gpt-4o-mini`), `LLM_FALLBACK_MODELS` (comma-separated, tried in
    order after the primary model fails), `LLM_TIMEOUT_S`, `LLM_MAX_TOKENS`,
    `LLM_MAX_CALLS_PER_MINUTE`, `LLM_DAILY_BUDGET_USD`.
    """

    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()
        self._rate_limiter = _RedisRateLimiter(
            self._settings.redis_url, self._settings.llm_max_calls_per_minute
        )
        self._budget = _RedisBudget(self._settings.redis_url, self._settings.llm_daily_budget_usd)
        self.calls: list[LLMCallRecord] = []
        self.total_cost_usd: float = 0.0

    def _models(self) -> list[str]:
        models = [self._settings.llm_provider_model]
        models.extend(
            m.strip() for m in self._settings.llm_fallback_models.split(",") if m.strip()
        )
        return models

    async def complete(
        self,
        prompt: str,
        *,
        system: str | None = None,
        temperature: float = 0.0,
        prompt_version: str | None = None,
    ) -> str:
        import litellm  # lazy: importing this module should never require network setup

        version = prompt_version or "unversioned"
        messages: list[dict[str, str]] = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})
        prompt_chars = len(system or "") + len(prompt)

        last_error: Exception | None = None
        for model in self._models():
            if not await self._rate_limiter.allow():
                last_error = RuntimeError(
                    f"rate limit: {model} exceeded LLM_MAX_CALLS_PER_MINUTE"
                    f"={self._settings.llm_max_calls_per_minute}"
                )
                logger.warning(str(last_error))
                continue

            input_price, output_price = _per_token_prices(model)
            estimated_cost = _estimate_token_count(
                " " * prompt_chars
            ) * input_price + self._settings.llm_max_tokens * output_price
            if not await self._budget.allows(estimated_cost):
                raise LLMBudgetExceeded(
                    f"LLM_DAILY_BUDGET_USD={self._settings.llm_daily_budget_usd} would be "
                    f"exceeded by an estimated ${estimated_cost:.4f} call to {model}; refusing"
                )

            start = time.monotonic()
            try:
                response = await litellm.acompletion(
                    model=model,
                    messages=messages,
                    temperature=temperature,
                    timeout=self._settings.llm_timeout_s,
                    max_tokens=self._settings.llm_max_tokens,
                )
            except Exception as exc:  # noqa: BLE001 - any provider error triggers fallback
                latency_ms = (time.monotonic() - start) * 1000
                last_error = exc
                self.calls.append(
                    LLMCallRecord(
                        model=model,
                        prompt_version=version,
                        input_tokens=0,
                        output_tokens=0,
                        latency_ms=latency_ms,
                        cost_usd=0.0,
                        ok=False,
                        error=f"{type(exc).__name__}: {exc}",
                    )
                )
                logger.warning("LLM call to %s failed (%s), trying next model", model, exc)
                continue

            latency_ms = (time.monotonic() - start) * 1000
            usage = getattr(response, "usage", None)
            input_tokens = int(getattr(usage, "prompt_tokens", 0) or 0)
            output_tokens = int(getattr(usage, "completion_tokens", 0) or 0)
            try:
                cost = float(litellm.completion_cost(completion_response=response))
            except Exception:  # noqa: BLE001 - cost tracking must never break a successful call
                cost = 0.0

            await self._budget.record_spend(cost)
            self.total_cost_usd += cost
            self.calls.append(
                LLMCallRecord(
                    model=model,
                    prompt_version=version,
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                    latency_ms=latency_ms,
                    cost_usd=cost,
                    ok=True,
                )
            )
            content = response.choices[0].message.content
            return str(content or "")

        raise LLMAllModelsFailed(f"every model failed ({self._models()}); last error: {last_error}")


@dataclass
class _ScriptEntry:
    pattern: re.Pattern[str]
    response: str


class ScriptedLLMClient:
    """Deterministic `AgentLLMClient` driven by `fixtures/llm_scripts/*.json`.

    Used whenever `LLM=fake` (always true in tests/CI) and by `make
    eval-agents`'s scripted run. Each script file is a JSON list of
    `{"pattern": <regex, matched with re.search, re.IGNORECASE|re.DOTALL,
    against "<system>\\n<prompt>">, "response": <object>}` entries, tried in
    order; the first match wins and its `response` is `json.dumps`'d back
    into the string `complete` returns. `fixtures/llm_scripts/
    default_fake.json`'s last entry per node is a catch-all `.*` (matched
    after node-specific patterns, which every prompt in `agents.prompts`
    makes identifiable via a `TASK: <node>` marker) so an arbitrary,
    non-planted story still gets a safe, generic default instead of a
    `LookupError`.
    """

    def __init__(
        self,
        script_paths: list[Path] | None = None,
        *,
        extra_entries: list[dict[str, Any]] | None = None,
    ) -> None:
        self.calls: list[LLMCallRecord] = []
        self.total_cost_usd: float = 0.0
        self._entries: list[_ScriptEntry] = []
        # extra_entries first: a caller-supplied override must win over a
        # same-task catch-all loaded from script_paths (e.g. agents/tests'
        # own per-test entries vs fixtures/llm_scripts/default_fake.json's
        # generic ".*" fallback for that same TASK marker).
        if extra_entries:
            self._entries.extend(self._compile(extra_entries))
        for path in script_paths or []:
            self._entries.extend(self._load(path))

    @staticmethod
    def _compile(raw_entries: list[dict[str, Any]]) -> list[_ScriptEntry]:
        return [
            _ScriptEntry(
                pattern=re.compile(entry["pattern"], re.IGNORECASE | re.DOTALL),
                response=json.dumps(entry["response"]),
            )
            for entry in raw_entries
        ]

    @classmethod
    def _load(cls, path: Path) -> list[_ScriptEntry]:
        raw_entries = json.loads(path.read_text(encoding="utf-8"))
        return cls._compile(raw_entries)

    async def complete(
        self,
        prompt: str,
        *,
        system: str | None = None,
        temperature: float = 0.0,
        prompt_version: str | None = None,
    ) -> str:
        haystack = f"{system or ''}\n{prompt}"
        for entry in self._entries:
            if entry.pattern.search(haystack):
                self.calls.append(
                    LLMCallRecord(
                        model="scripted-fake",
                        prompt_version=prompt_version or "unversioned",
                        input_tokens=len(haystack.split()),
                        output_tokens=len(entry.response.split()),
                        latency_ms=0.0,
                        cost_usd=0.0,
                        ok=True,
                    )
                )
                return entry.response
        raise LookupError(
            f"ScriptedLLMClient: no script entry matched this prompt (len={len(haystack)}); "
            "add a pattern to fixtures/llm_scripts/default_fake.json or pass extra_entries"
        )


def build_llm_client(settings: Settings | None = None) -> AgentLLMClient:
    """`LLM=fake` (default; always used in tests/CI) or `LLM=real` (LiteLLM)."""
    s = settings or get_settings()
    if s.llm == "fake":
        return ScriptedLLMClient([Path(s.llm_script_path)])
    return LiteLLMClient(s)
