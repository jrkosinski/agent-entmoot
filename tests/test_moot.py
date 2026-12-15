"""The scheduler."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from agent_commons import (
    Action,
    Agent,
    AgentSpec,
    Capability,
    Message,
    SpecError,
    Turn,
    agent_from,
    load,
    parse_spec,
)

from agent_entmoot import Record, Transcript, read_moot, run
from agent_entmoot.moot import MootCannotRunError, participants_of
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


def _failing(*names: str, on: tuple[int, ...] | None = None) -> object:
    """A loader whose named participants fail: every turn, or only their own turns `on` lists."""

    def loader(path: Path) -> Agent:
        agent = load(path)
        if agent.name not in names:
            return agent
        return agent_from(agent.spec, using=Flaky(agent.backend, on))

    return loader


class Flaky:
    """Fails the turns `on` lists, counted from one, or every turn; takes the others as `inner`."""

    name = "flaky"

    def __init__(self, inner: object, on: tuple[int, ...] | None) -> None:
        self.inner, self.on, self.taken = inner, on, 0

    def run(
        self, spec: AgentSpec, messages: Sequence[Message], tools: Sequence[Capability]
    ) -> Turn:
        """Fail, or take the turn."""
        self.taken += 1
        if self.on is None or self.taken in self.on:
            raise RuntimeError(f"{spec.name} is out of order")
        return self.inner.run(spec, messages, tools)  # type: ignore[attr-defined,no-any-return]


def _continuing(hello: Path, cap: int) -> MootSpec:
    return replace(read_moot(hello), on_error="continue", failures_in_a_row=cap)


def test_a_participant_that_keeps_failing_loses_its_seat(hello: Path, tmp_path: Path) -> None:
    transcript = Transcript(tmp_path / "t.jsonl")
    seen: list[Record] = []
    outcome = run(_continuing(hello, 2), transcript, load=_failing("skeptic"), watch=seen.append)  # type: ignore[arg-type]
    records = list(transcript)
    assert [(r.speaker, r.ok) for r in records] == [
        ("greeter", True),
        ("skeptic", False),
        ("bard", True),
        ("greeter", True),
        ("skeptic", False),  # the second in a row: its seat goes
        ("bard", True),
        ("greeter", True),  # says goodbye
    ]
    assert [r.turn for r in records if r.unseated] == [5]
    assert seen == records
    assert outcome.unseated == ("skeptic",)
    assert outcome.failed == 2
    assert outcome.stopped_by == "phrase"


def test_a_good_turn_starts_the_count_again(hello: Path, tmp_path: Path) -> None:
    transcript = Transcript(tmp_path / "t.jsonl")
    loader = _failing("skeptic", on=(1, 3))  # its first and third turns, the 2nd and 8th
    spec = replace(_continuing(hello, 2), stop=Stop(turns=8))
    outcome = run(spec, transcript, load=loader)  # type: ignore[arg-type]
    assert outcome.turns == 8
    assert outcome.unseated == ()
    assert outcome.failed == 2
    assert not any(r.unseated for r in transcript)


def test_a_moot_with_no_one_left_stops(hello: Path, tmp_path: Path) -> None:
    transcript = Transcript(tmp_path / "t.jsonl")
    outcome = run(_continuing(hello, 2), transcript, load=failing_loader)
    assert [(r.speaker, r.unseated) for r in transcript] == [
        ("greeter", False),
        ("skeptic", False),
        ("bard", False),
        ("greeter", True),
        ("skeptic", True),
        ("bard", True),
    ]
    assert outcome.turns == 6
    assert outcome.stopped_by == "failures"
    assert outcome.unseated == ("greeter", "skeptic", "bard")


def test_only_a_failed_turn_costs_a_seat(hello: Path, tmp_path: Path) -> None:
    spec = _continuing(hello, 1)
    outcome = run(spec, Transcript(tmp_path / "t.jsonl"))
    assert outcome.unseated == ()
    assert outcome.stopped_by == "phrase"


class Acting:
    """Takes every turn with one call to a tool, its input and its result as long as told."""

    name = "acting"

    def __init__(self, size: int) -> None:
        self.size = size

    def run(
        self, spec: AgentSpec, messages: Sequence[Message], tools: Sequence[Capability]
    ) -> Turn:
        """Call `look`, then answer."""
        del messages, tools
        look = Action("look", {"for": "x" * self.size}, "y" * self.size, True)
        return Turn(text=f"{spec.name} looked.", actions=(look,))


def test_the_transcript_cuts_an_actions_input_and_result(hello: Path, tmp_path: Path) -> None:
    def loader(path: Path) -> Agent:
        return agent_from(load(path).spec, using=Acting(100 if "greeter" in path.name else 5))

    spec = replace(read_moot(hello), cut_actions_at=20, stop=Stop(turns=2))
    transcript = Transcript(tmp_path / "t.jsonl")
    run(spec, transcript, load=loader)
    long, short = (r.actions[0] for r in transcript)
    assert long == {
        "tool": "look",
        "input": {"for": "xxxxxxxxxxxxxxxxxxxx… [100 characters, cut]"},
        "output": "yyyyyyyyyyyyyyyyyyyy… [100 characters, cut]",
        "ok": True,
        "cut": True,
    }
    assert short == {"tool": "look", "input": {"for": "xxxxx"}, "output": "yyyyy", "ok": True}


def test_a_result_json_cant_hold_is_kept_as_its_repr(hello: Path, tmp_path: Path) -> None:
    class Imaging(Acting):
        def run(
            self, spec: AgentSpec, messages: Sequence[Message], tools: Sequence[Capability]
        ) -> Turn:
            """Return a picture's bytes."""
            del messages, tools
            return Turn(text=f"{spec.name} drew.", actions=(Action("draw", {}, b"\x89PNG"),))

    def loader(path: Path) -> Agent:
        return agent_from(load(path).spec, using=Imaging(0))

    transcript = Transcript(tmp_path / "t.jsonl")
    run(replace(read_moot(hello), stop=Stop(turns=1)), transcript, load=loader)
    [record] = transcript
    assert record.actions[0]["output"] == "b'\\x89PNG'"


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

    def check(self, spec: AgentSpec, tools: Sequence[Capability]) -> None:
        """Refuse."""
        del tools
        raise SpecError(f"{spec.name}: not here")

    def run(
        self, spec: AgentSpec, messages: Sequence[Message], tools: Sequence[Capability]
    ) -> Turn:
        """Never reached."""
        raise AssertionError((spec, messages, tools))


def _refusing(path: Path) -> Agent:
    return agent_from(load(path).spec, using=Refusing())


def test_the_check_is_the_seats_own_backends(hello: Path) -> None:
    with pytest.raises(MootCannotRunError, match="greeter: not here"):
        participants_of(read_moot(hello), load=_refusing)


def test_every_refusal_is_named_at_once(hello: Path) -> None:
    with pytest.raises(MootCannotRunError) as raised:
        participants_of(read_moot(hello), load=_refusing)
    lines = str(raised.value).splitlines()
    assert lines[0] == "3 participants can't run:"
    assert lines[1:] == ["greeter: not here", "skeptic: not here", "bard: not here"]


class Broken(Refusing):
    """A backend whose check fails in a way no one planned for."""

    def check(self, spec: AgentSpec, tools: Sequence[Capability]) -> None:
        """Break."""
        del tools
        raise RuntimeError(f"no home for {spec.name}")


def test_a_check_that_breaks_is_reported_like_a_refusal(hello: Path) -> None:
    def broken(path: Path) -> Agent:
        return agent_from(load(path).spec, using=Broken())

    with pytest.raises(MootCannotRunError, match="greeter: RuntimeError: no home for greeter"):
        participants_of(read_moot(hello), load=broken)


def test_the_checks_run_before_the_first_turn(hello: Path, tmp_path: Path) -> None:
    transcript = Transcript(tmp_path / "t.jsonl")
    with pytest.raises(MootCannotRunError):
        run(read_moot(hello), transcript, load=_refusing)
    assert list(transcript) == []


def test_a_renamed_participant_knows_its_own_messages(hello: Path, tmp_path: Path) -> None:
    transcript = Transcript(tmp_path / "t.jsonl")
    run(read_moot(hello), transcript, sleep=lambda _: None)
    said = [r.text for r in transcript if r.speaker == "bard"]
    assert said == [
        "Hello, said the morning to the moss.",
        "Grey as a heron, standing in the stream.",
    ]


class Willing(Refusing):
    """A backend whose check passes every spec."""

    def __init__(self) -> None:
        self.checked: list[tuple[str, tuple[Capability, ...]]] = []

    def check(self, spec: AgentSpec, tools: Sequence[Capability]) -> None:
        """Pass, noting the tools."""
        self.checked.append((spec.name, tuple(tools)))


def test_a_check_that_passes_lets_the_moot_run(hello: Path) -> None:
    def willing(path: Path) -> Agent:
        return agent_from(load(path).spec, using=Willing())

    assert participants_of(read_moot(hello), load=willing) == ["greeter", "skeptic", "bard"]


def test_the_check_is_given_the_tools_the_moot_grants(hello: Path) -> None:
    granted = parse_spec(
        {
            "name": "t",
            "instructions": "x",
            "capabilities": [{"MCP": {"id": "w", "url": "https://w"}}],
        }
    ).capabilities
    spec = read_moot(hello)
    first, *rest = spec.participants
    spec = replace(spec, participants=(replace(first, tools=granted), *rest))
    backend = Willing()

    def willing(path: Path) -> Agent:
        return agent_from(load(path).spec, using=backend)

    participants_of(spec, load=willing)
    assert backend.checked == [("greeter", tuple(granted)), ("skeptic", ()), ("bard", ())]


def test_opened_comes_after_the_checks_and_before_the_first_turn(
    hello: Path, tmp_path: Path
) -> None:
    said: list[str] = []
    outcome = run(
        read_moot(hello),
        Transcript(tmp_path / "t.jsonl"),
        sleep=lambda _: None,
        opened=lambda: said.append("opened"),
        watch=lambda record: said.append(record.speaker),
        turns=2,
    )
    assert said == ["opened", "greeter", "skeptic"]
    assert outcome.turns == 2
    said.clear()
    with pytest.raises(MootCannotRunError):
        run(
            read_moot(hello),
            Transcript(tmp_path / "u.jsonl"),
            load=_refusing,
            opened=lambda: said.append("opened"),
        )
    assert said == []
