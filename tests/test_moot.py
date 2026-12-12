"""The scheduler."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from agent_commons import (
    Agent,
    AgentSpec,
    Capability,
    Message,
    SpecError,
    Turn,
    agent_from,
    load,
)

from agent_entmoot import Record, Transcript, read_moot, run
from agent_entmoot.moot import participants_of
from agent_entmoot.spec import MootSpec, Participant, Stop
from conftest import failing_loader


def ticking() -> tuple[list[float], object]:
    start = datetime(2026, 12, 12, 10, 0, tzinfo=UTC)
    ticks: list[float] = []

    def now() -> datetime:
        return start + timedelta(seconds=len(ticks))

    return ticks, now


def test_round_robin_until_the_phrase(hello: Path, tmp_path: Path) -> None:
    transcript = Transcript(tmp_path / "t.jsonl")
    ticks, now = ticking()
    seen: list[Record] = []
    outcome = run(
        read_moot(hello),
        transcript,
        sleep=ticks.append,
        now=now,  # type: ignore[arg-type]
        watch=seen.append,
    )
    records = list(transcript)
    assert [r.speaker for r in records] == [
        "greeter",
        "skeptic",
        "bard",
        "greeter",
        "skeptic",
        "bard",
        "greeter",
    ]
    assert records[-1].text.endswith("Goodbye.")
    assert outcome.turns == 7
    assert outcome.failed == 0
    assert outcome.stopped_by == "phrase"
    assert seen == records
    assert ticks == []  # the example's pace is zero
    assert len({r.trace_id for r in records}) == 1
    assert records[0].trace_id == outcome.trace_id
    assert len({r.span_id for r in records}) == 7
    assert all(r.model == "scripted" and r.ok for r in records)
    assert [r.turn for r in records] == list(range(1, 8))
    assert records[0].at == "2026-12-12T10:00:00+00:00"


def test_turns_and_pace_overrides(hello: Path, tmp_path: Path) -> None:
    ticks: list[float] = []
    outcome = run(
        read_moot(hello), Transcript(tmp_path / "t.jsonl"), sleep=ticks.append, turns=4, pace=0.5
    )
    assert outcome.turns == 4
    assert outcome.stopped_by == "turns"
    assert ticks == [0.5, 0.5, 0.5]  # between turns, never after the last


def test_a_failure_stops_the_moot_by_default(hello: Path, tmp_path: Path) -> None:
    transcript = Transcript(tmp_path / "t.jsonl")
    outcome = run(read_moot(hello), transcript, load=failing_loader)
    records = list(transcript)
    assert outcome.turns == 1
    assert outcome.failed == 1
    assert outcome.stopped_by == "error"
    assert records[0].ok is False
    assert records[0].error == "RuntimeError: greeter is out of order"
    assert records[0].text == ""


def test_a_failure_is_skipped_when_told_to_continue(hello: Path, tmp_path: Path) -> None:
    spec = read_moot(hello)
    spec = MootSpec(**{**spec.__dict__, "on_error": "continue"})
    transcript = Transcript(tmp_path / "t.jsonl")
    outcome = run(spec, transcript, load=failing_loader, turns=3)
    assert outcome.turns == 3
    assert outcome.failed == 3
    assert outcome.stopped_by == "turns"
    assert all(not r.ok for r in transcript)


def test_participants_need_distinct_names(hello: Path) -> None:
    spec = read_moot(hello)
    first = spec.participants[0]
    doubled = MootSpec(**{**spec.__dict__, "participants": (first, first)})
    with pytest.raises(ValueError, match="share a name: greeter"):
        participants_of(doubled)
    clash = MootSpec(**{**spec.__dict__, "participants": (Participant(first.agent, "host"),)})
    with pytest.raises(ValueError, match="host's name"):
        participants_of(clash)


def test_participants_of_names_them(hello: Path) -> None:
    assert list(participants_of(read_moot(hello))) == ["greeter", "skeptic", "bard"]


def test_stop_without_phrase_runs_to_the_turn_limit(hello: Path, tmp_path: Path) -> None:
    spec = read_moot(hello)
    spec = MootSpec(**{**spec.__dict__, "stop": Stop(turns=2)})
    outcome = run(spec, Transcript(tmp_path / "t.jsonl"))
    assert (outcome.turns, outcome.stopped_by) == (2, "turns")


class Refusing:
    """A backend whose check refuses every spec."""

    name = "refusing"

    def check(self, spec: AgentSpec) -> None:
        """Refuse."""
        raise SpecError(f"{spec.name}: not here")

    def run(
        self, spec: AgentSpec, messages: Sequence[Message], tools: Sequence[Capability]
    ) -> Turn:
        """Never reached."""
        raise AssertionError((spec, messages, tools))


def test_the_check_is_the_seats_own_backends(hello: Path) -> None:
    def refusing(path: Path) -> Agent:
        return agent_from(load(path).spec, using=Refusing())

    with pytest.raises(SpecError, match="greeter: not here"):
        participants_of(read_moot(hello), load=refusing)
