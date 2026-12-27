from contracts.fakes import FakeLLMClient


async def test_complete_is_deterministic() -> None:
    client = FakeLLMClient()
    a = await client.complete("Is this claim true?", system="You are a fact-checker.")
    b = await client.complete("Is this claim true?", system="You are a fact-checker.")
    assert a == b


async def test_complete_varies_with_prompt() -> None:
    client = FakeLLMClient()
    a = await client.complete("prompt one")
    b = await client.complete("prompt two")
    assert a != b
