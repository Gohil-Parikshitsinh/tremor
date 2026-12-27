"""Deterministic, network-free implementations of every `contracts.interfaces` Protocol.

Every later phase's tests should depend on these fakes first, and on the real
implementation (Phase A/B/agents) only where the test is specifically about that
real implementation.
"""

from contracts.fakes.connector import FakeConnector
from contracts.fakes.embedder import FakeEmbedder
from contracts.fakes.enricher import FakeEnricher
from contracts.fakes.evidence_search import FakeEvidenceSearch
from contracts.fakes.geocoder import FakeGeocoder
from contracts.fakes.llm_client import FakeLLMClient
from contracts.fakes.signal_detector import FakeSignalDetector
from contracts.fakes.story_detector import FakeStoryDetector
from contracts.fakes.verifier import FakeVerifier

__all__ = [
    "FakeConnector",
    "FakeEmbedder",
    "FakeEnricher",
    "FakeEvidenceSearch",
    "FakeGeocoder",
    "FakeLLMClient",
    "FakeSignalDetector",
    "FakeStoryDetector",
    "FakeVerifier",
]
