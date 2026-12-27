"""Every fake must be a structural match for its Protocol.

`runtime_checkable` Protocols only check method *names* exist, not full
signatures — the behavioural tests in the other test modules cover signatures
and output validity. This file is the single place that pairs each fake with
the interface it claims to satisfy, so a renamed method or dropped fake is
caught immediately.
"""

from typing import Protocol

from contracts import interfaces
from contracts.fakes import (
    FakeConnector,
    FakeEmbedder,
    FakeEnricher,
    FakeEvidenceSearch,
    FakeGeocoder,
    FakeLLMClient,
    FakeSignalDetector,
    FakeStoryDetector,
    FakeVerifier,
)

FAKE_TO_PROTOCOL = {
    FakeConnector: interfaces.Connector,
    FakeEnricher: interfaces.Enricher,
    FakeGeocoder: interfaces.Geocoder,
    FakeEmbedder: interfaces.Embedder,
    FakeStoryDetector: interfaces.StoryDetector,
    FakeSignalDetector: interfaces.SignalDetector,
    FakeVerifier: interfaces.Verifier,
    FakeLLMClient: interfaces.LLMClient,
    FakeEvidenceSearch: interfaces.EvidenceSearch,
}


def test_every_interface_has_a_fake() -> None:
    def _is_declared_protocol(obj: object) -> bool:
        return (
            isinstance(obj, type)
            and bool(getattr(obj, "_is_protocol", False))
            and obj is not Protocol
        )

    declared_protocols = {
        name for name, obj in vars(interfaces).items() if _is_declared_protocol(obj)
    }
    assert declared_protocols == {protocol.__name__ for protocol in FAKE_TO_PROTOCOL.values()}


def test_fakes_satisfy_their_protocol() -> None:
    for fake_cls, protocol in FAKE_TO_PROTOCOL.items():
        instance = fake_cls()
        assert isinstance(instance, protocol), (
            f"{fake_cls.__name__} does not satisfy {protocol.__name__}"
        )
