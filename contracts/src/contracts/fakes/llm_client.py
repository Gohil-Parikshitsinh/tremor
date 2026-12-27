from __future__ import annotations

import hashlib

from contracts.interfaces import LLMClient


class FakeLLMClient:
    """Deterministic, template-based stand-in for a real LLM call.

    Satisfies the `LLMClient` protocol. Never calls a network or loads a model;
    it only proves the agent graph's wiring without needing real inference.
    """

    async def complete(
        self, prompt: str, *, system: str | None = None, temperature: float = 0.0
    ) -> str:
        digest = hashlib.sha256((system or "").encode() + prompt.encode()).hexdigest()[:8]
        return f"[fake-llm:{digest}] acknowledged {len(prompt)} chars of prompt"


_: LLMClient = FakeLLMClient()
