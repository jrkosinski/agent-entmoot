"""Shared test fixtures: the example moot, and agents that fail."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

import pytest
from agent_commons import Agent, AgentSpec, Capability, Message, Turn, agent_from, load

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
HELLO = EXAMPLES / "hello" / "moot.yaml"


class FailingBackend:
    """Raises on every turn."""

    name = "failing"

    def run(
        self, spec: AgentSpec, messages: Sequence[Message], tools: Sequence[Capability]
    ) -> Turn:
        """Fail."""
        del messages, tools
        raise RuntimeError(f"{spec.name} is out of order")


def failing_loader(path: Path) -> Agent:
    """Load the spec at `path`, on a backend that fails."""
    return agent_from(load(path).spec, using=FailingBackend())


@pytest.fixture
def hello() -> Path:
    return HELLO


@pytest.fixture(autouse=True)
def _no_telemetry_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    """The shell's OpenTelemetry, trace and proxy settings, set aside: the tests set their own."""
    import os

    for name in list(os.environ):
        if name.startswith("OTEL_") or name.lower() in {
            "http_proxy",
            "https_proxy",
            "all_proxy",
            "traceparent",
            "tracestate",
        }:
            monkeypatch.delenv(name)
