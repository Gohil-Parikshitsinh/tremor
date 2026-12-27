from contracts.fakes import FakeEmbedder
from contracts.models import EMBEDDING_DIM


async def test_embed_is_deterministic_and_right_shape() -> None:
    embedder = FakeEmbedder()
    a = await embedder.embed("hello world")
    b = await embedder.embed("hello world")
    assert a == b
    assert len(a) == EMBEDDING_DIM


async def test_embed_differs_for_different_text() -> None:
    embedder = FakeEmbedder()
    a = await embedder.embed("hello world")
    b = await embedder.embed("goodbye world")
    assert a != b


async def test_embed_batch_matches_single_embed() -> None:
    embedder = FakeEmbedder()
    texts = ["one", "two", "three"]
    batch = await embedder.embed_batch(texts)
    singles = [await embedder.embed(text) for text in texts]
    assert batch == singles
