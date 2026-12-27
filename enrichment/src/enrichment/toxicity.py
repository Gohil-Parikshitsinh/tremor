"""Multilingual toxicity classifier.

Model: `textdetox/xlmr-large-toxicity-classifier` (XLM-RoBERTa-large fine-tuned
for binary toxic/neutral classification; see its model card's language tags:
en, ru, uk, de, es, am, ar, zh, **hi**). It explicitly covers Hindi. It does
**not** list Gujarati — recorded as PB-002 in docs/DECISIONS.md; Gujarati (and
Hinglish) text is still scored, since XLM-RoBERTa's own pretraining corpus
includes Gujarati and code-mixed text, but without a dedicated fine-tuning
signal for it specifically (documented gap, see docs/ENRICHMENT.md).

`Settings.toxicity_classifier` ("fake" | "real") selects between
`FakeToxicityClassifier` (deterministic keyword scorer, always used in tests
and CI) and `RealToxicityClassifier` (lazy-loaded once per worker process).
"""

from __future__ import annotations

from typing import Protocol

from enrichment.config import get_settings

_FAKE_TOXIC_WORDS: tuple[str, ...] = (
    "hate",
    "idiot",
    "traitor",
    "scum",
    "shut up",
    "disgusting",
    "कुत्ता",
    "गद्दार",
    "કૂતરો",
)


class ToxicityClassifier(Protocol):
    def score(self, text: str) -> float: ...

    def score_batch(self, texts: list[str]) -> list[float]: ...


class FakeToxicityClassifier:
    """Deterministic keyword-based stand-in. No model download, no network."""

    def score(self, text: str) -> float:
        lowered = text.lower()
        hits = sum(1 for word in _FAKE_TOXIC_WORDS if word in lowered)
        return min(1.0, hits / 2)

    def score_batch(self, texts: list[str]) -> list[float]:
        return [self.score(text) for text in texts]


class RealToxicityClassifier:
    """Lazily loads the real model once per process; batches inference."""

    def __init__(self, model_name: str | None = None) -> None:
        self._model_name = model_name or get_settings().toxicity_model_name
        self._pipeline: object | None = None

    def _ensure_loaded(self) -> object:
        if self._pipeline is None:
            import torch
            from transformers import pipeline as hf_pipeline

            self._pipeline = hf_pipeline(
                "text-classification",
                model=self._model_name,
                top_k=None,
                truncation=True,
                device=0 if torch.cuda.is_available() else -1,
            )
        return self._pipeline

    def score(self, text: str) -> float:
        return self.score_batch([text])[0]

    def score_batch(self, texts: list[str]) -> list[float]:
        if not texts:
            return []
        pipe = self._ensure_loaded()
        results = pipe(list(texts), batch_size=8)  # type: ignore[operator]
        scores: list[float] = []
        for result in results:
            toxic = next((r["score"] for r in result if r["label"] == "toxic"), 0.0)
            scores.append(float(toxic))
        return scores


_real_classifier: RealToxicityClassifier | None = None


def get_toxicity_classifier() -> ToxicityClassifier:
    settings = get_settings()
    if settings.toxicity_classifier == "fake":
        return FakeToxicityClassifier()
    global _real_classifier
    if _real_classifier is None:
        _real_classifier = RealToxicityClassifier()
    return _real_classifier
