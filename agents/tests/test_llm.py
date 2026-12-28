from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import date

import litellm
import pytest
from agents.config import Settings
from agents.llm import LiteLLMClient, LLMAllModelsFailed, LLMBudgetExceeded, ScriptedLLMClient
from redis.asyncio import Redis

# Same env var (same default) every Settings class in this repo reads.
REDIS_URL = os.environ.get("REDIS_URL", "redis://localhost:6379/0")


def _settings(**overrides: object) -> Settings:
    base = dict(
        redis_url=REDIS_URL,
        llm_provider_model="ollama/llama3.1",
        llm_fallback_models="",
        llm_max_calls_per_minute=0,  # unlimited by default in tests
        llm_daily_budget_usd=0.0,
        llm_timeout_s=5.0,
        llm_max_tokens=64,
    )
    base.update(overrides)
    return Settings(**base)  # type: ignore[arg-type]


@dataclass
class _FakeUsage:
    prompt_tokens: int
    completion_tokens: int


@dataclass
class _FakeMessage:
    content: str


@dataclass
class _FakeChoice:
    message: _FakeMessage


@dataclass
class _FakeResponse:
    choices: list[_FakeChoice]
    usage: _FakeUsage


def _fake_response(content: str, *, prompt_tokens: int = 10, completion_tokens: int = 5) -> object:
    return _FakeResponse(
        choices=[_FakeChoice(message=_FakeMessage(content=content))],
        usage=_FakeUsage(prompt_tokens=prompt_tokens, completion_tokens=completion_tokens),
    )


async def _flush_daily_cost_key() -> None:
    redis = Redis.from_url(REDIS_URL)
    try:
        await redis.delete(f"tremor:llm-daily-cost:{date.today().isoformat()}")
    finally:
        await redis.aclose()


async def _flush_rate_limit_keys() -> None:
    redis = Redis.from_url(REDIS_URL)
    try:
        import time

        bucket = int(time.time() // 60)
        await redis.delete(f"tremor:llm-calls:{bucket}")
    finally:
        await redis.aclose()


async def test_complete_success_records_tokens_latency_cost(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _flush_daily_cost_key()

    async def fake_acompletion(**kwargs: object) -> object:
        return _fake_response("hello world")

    monkeypatch.setattr(litellm, "acompletion", fake_acompletion)
    monkeypatch.setattr(litellm, "completion_cost", lambda **kw: 0.0021)

    client = LiteLLMClient(_settings())
    result = await client.complete("prompt text", system="sys", prompt_version="v1")

    assert result == "hello world"
    assert len(client.calls) == 1
    record = client.calls[0]
    assert record.ok is True
    assert record.model == "ollama/llama3.1"
    assert record.prompt_version == "v1"
    assert record.input_tokens == 10
    assert record.output_tokens == 5
    assert record.cost_usd == pytest.approx(0.0021)
    assert record.latency_ms >= 0
    assert client.total_cost_usd == pytest.approx(0.0021)


async def test_complete_falls_back_to_next_model_on_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _flush_daily_cost_key()
    calls: list[str] = []

    async def fake_acompletion(*, model: str, **kwargs: object) -> object:
        calls.append(model)
        if model == "ollama/llama3.1":
            raise litellm.APIConnectionError(  # type: ignore[attr-defined]
                message="boom", llm_provider="ollama", model="ollama/llama3.1"
            )
        return _fake_response("fallback response")

    monkeypatch.setattr(litellm, "acompletion", fake_acompletion)
    monkeypatch.setattr(litellm, "completion_cost", lambda **kw: 0.0)

    client = LiteLLMClient(_settings(llm_fallback_models="ollama/mistral"))
    result = await client.complete("prompt text")

    assert result == "fallback response"
    assert calls == ["ollama/llama3.1", "ollama/mistral"]
    assert [c.ok for c in client.calls] == [False, True]
    assert client.calls[0].error is not None


async def test_complete_falls_back_on_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    await _flush_daily_cost_key()

    async def fake_acompletion(*, model: str, **kwargs: object) -> object:
        if model == "ollama/llama3.1":
            raise litellm.Timeout(  # type: ignore[attr-defined]
                message="timed out", model=model, llm_provider="ollama"
            )
        return _fake_response("ok after timeout")

    monkeypatch.setattr(litellm, "acompletion", fake_acompletion)
    monkeypatch.setattr(litellm, "completion_cost", lambda **kw: 0.0)

    client = LiteLLMClient(_settings(llm_fallback_models="ollama/mistral"))
    result = await client.complete("prompt text")
    assert result == "ok after timeout"


async def test_complete_raises_when_every_model_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    await _flush_daily_cost_key()

    async def fake_acompletion(**kwargs: object) -> object:
        raise litellm.RateLimitError(  # type: ignore[attr-defined]
            message="rate limited", llm_provider="ollama", model="x"
        )

    monkeypatch.setattr(litellm, "acompletion", fake_acompletion)

    client = LiteLLMClient(_settings(llm_fallback_models="ollama/mistral"))
    with pytest.raises(LLMAllModelsFailed):
        await client.complete("prompt text")
    assert len(client.calls) == 2
    assert all(not c.ok for c in client.calls)


async def test_rate_limit_enforced_via_redis_across_two_clients(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Two separate `LiteLLMClient` instances (simulating two worker
    processes) share the same Redis-backed call counter."""
    await _flush_rate_limit_keys()
    await _flush_daily_cost_key()

    async def fake_acompletion(**kwargs: object) -> object:
        return _fake_response("ok")

    monkeypatch.setattr(litellm, "acompletion", fake_acompletion)
    monkeypatch.setattr(litellm, "completion_cost", lambda **kw: 0.0)

    settings = _settings(llm_max_calls_per_minute=1, llm_fallback_models="")
    client_a = LiteLLMClient(settings)
    client_b = LiteLLMClient(settings)

    result_a = await client_a.complete("first call")
    assert result_a == "ok"

    with pytest.raises(LLMAllModelsFailed):
        await client_b.complete("second call, same minute")


async def test_budget_zero_refuses_a_known_paid_model_without_calling_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _flush_daily_cost_key()

    async def fail_if_called(**kwargs: object) -> object:
        raise AssertionError("acompletion should never be called when the budget refuses")

    monkeypatch.setattr(litellm, "acompletion", fail_if_called)

    # gpt-4o-mini has a non-zero price in litellm's own pricing table.
    client = LiteLLMClient(_settings(llm_provider_model="gpt-4o-mini", llm_daily_budget_usd=0.0))
    with pytest.raises(LLMBudgetExceeded):
        await client.complete("prompt text")
    assert client.calls == []


async def test_budget_zero_still_allows_a_free_local_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _flush_daily_cost_key()

    async def fake_acompletion(**kwargs: object) -> object:
        return _fake_response("ok")

    monkeypatch.setattr(litellm, "acompletion", fake_acompletion)
    monkeypatch.setattr(litellm, "completion_cost", lambda **kw: 0.0)

    client = LiteLLMClient(
        _settings(llm_provider_model="ollama/llama3.1", llm_daily_budget_usd=0.0)
    )
    result = await client.complete("prompt text")
    assert result == "ok"


async def test_api_keys_are_never_logged_in_call_records(monkeypatch: pytest.MonkeyPatch) -> None:
    await _flush_daily_cost_key()
    monkeypatch.setenv("OPENAI_API_KEY", "sk-super-secret-test-value")

    async def fake_acompletion(**kwargs: object) -> object:
        return _fake_response("ok")

    monkeypatch.setattr(litellm, "acompletion", fake_acompletion)
    monkeypatch.setattr(litellm, "completion_cost", lambda **kw: 0.0)

    client = LiteLLMClient(_settings())
    await client.complete("prompt", system="system prompt")

    serialized = json.dumps([c.to_dict() for c in client.calls])
    assert "sk-super-secret-test-value" not in serialized
    assert "sk-super-secret-test-value" not in repr(client.calls)


# --- ScriptedLLMClient ---


async def test_scripted_llm_client_matches_in_order(tmp_path: object) -> None:
    import pathlib

    script_path = pathlib.Path(str(tmp_path)) / "script.json"
    script_path.write_text(
        json.dumps(
            [
                {"pattern": "TASK: triage.*anand", "response": {"ok": "anand"}},
                {"pattern": "TASK: triage", "response": {"ok": "generic"}},
            ]
        )
    )
    client = ScriptedLLMClient([script_path])
    anand = await client.complete("story about Anand water", system="TASK: triage")
    assert json.loads(anand) == {"ok": "anand"}
    other = await client.complete("story about something else", system="TASK: triage")
    assert json.loads(other) == {"ok": "generic"}


async def test_scripted_llm_client_raises_lookup_error_with_no_match() -> None:
    client = ScriptedLLMClient([])
    with pytest.raises(LookupError):
        await client.complete("anything", system="TASK: unknown")
