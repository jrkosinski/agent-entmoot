"""The scheduler."""

from __future__ import annotations

import os
from collections.abc import Callable, Sequence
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

from conftest import failing_loader
from council_of_the_wise import Record, Transcript, read_moot, run
from council_of_the_wise.moot import MootCannotRunError, participants_of
from council_of_the_wise.spec import MootSpec, Participant, Stop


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


def _scripted_moot(folder: Path, names: Sequence[str], more: str = "") -> MootSpec:
    """A moot of scripted agents, each saying '<name> 1', '<name> 2', and so on."""
    for name in names:
        lines = ", ".join(f'"{name} {n}"' for n in range(1, 6))
        (folder / f"{name}.yaml").write_text(
            f"name: {name}\nbackend: scripted\ninstructions: x\noptions: {{lines: [{lines}]}}\n",
            encoding="utf-8",
        )
    seated = "".join(f"  - agent: {name}.yaml\n" for name in names)
    (folder / "moot.yaml").write_text(
        f"name: m\nopening: Go.\nparticipants:\n{seated}stop:\n  turns: 9\n{more}",
        encoding="utf-8",
    )
    return read_moot(folder / "moot.yaml")


def _heard(
    heard: list[list[str]], load_from: Callable[[Path], Agent] = load
) -> Callable[[Path], Agent]:
    """A loader whose agents note what they were given, as 'speaker: text', before answering."""

    def loader(path: Path) -> Agent:
        agent = load_from(path)
        inner = agent.backend

        class Ear:
            name = "ear"

            def run(
                self, spec: AgentSpec, messages: Sequence[Message], tools: Sequence[Capability]
            ) -> Turn:
                heard.append([f"{m.speaker}: {m.content}" for m in messages])
                return inner.run(spec, messages, tools)

        return agent_from(agent.spec, using=Ear())

    return loader


def test_a_moot_goes_on_from_its_transcript(hello: Path, tmp_path: Path) -> None:
    whole = Transcript(tmp_path / "whole.jsonl")
    run(read_moot(hello), whole)
    transcript = Transcript(tmp_path / "t.jsonl")
    run(read_moot(hello), transcript, turns=3)
    heard: list[list[str]] = []
    outcome = run(read_moot(hello), transcript, load=_heard(heard))
    records = list(transcript)
    assert [r.turn for r in records] == list(range(1, 8))
    assert [r.text for r in records] == [r.text for r in whole]
    assert heard[0] == [f"host: {read_moot(hello).opening}"] + [
        f"{r.speaker}: {r.text}" for r in records[:3]
    ]
    assert outcome.turns == 7
    assert outcome.resumed_after == 3
    assert outcome.stopped_by == "phrase"
    assert outcome.failed == 0


def test_a_fresh_moot_resumes_after_nothing(hello: Path, tmp_path: Path) -> None:
    outcome = run(read_moot(hello), Transcript(tmp_path / "t.jsonl"), turns=2)
    assert outcome.resumed_after == 0


def test_a_finished_moot_stays_finished(hello: Path, tmp_path: Path) -> None:
    transcript = Transcript(tmp_path / "t.jsonl")
    run(read_moot(hello), transcript)
    seen: list[Record] = []
    outcome = run(read_moot(hello), transcript, watch=seen.append)
    assert len(list(transcript)) == 7
    assert seen == []
    assert (outcome.turns, outcome.resumed_after, outcome.stopped_by) == (7, 7, "phrase")


def test_the_turn_limit_counts_the_whole_conversation(hello: Path, tmp_path: Path) -> None:
    transcript = Transcript(tmp_path / "t.jsonl")
    run(read_moot(hello), transcript, turns=2)
    outcome = run(read_moot(hello), transcript, turns=4)
    assert [r.turn for r in transcript] == [1, 2, 3, 4]
    assert (outcome.turns, outcome.stopped_by) == (4, "turns")
    again = run(read_moot(hello), transcript, turns=4)
    assert len(list(transcript)) == 4
    assert (again.turns, again.resumed_after, again.stopped_by) == (4, 4, "turns")


def test_a_participant_added_since_takes_its_place_in_the_order(tmp_path: Path) -> None:
    transcript = Transcript(tmp_path / "t.jsonl")
    run(_scripted_moot(tmp_path, ["a", "b"]), transcript, turns=2)
    heard: list[list[str]] = []
    run(_scripted_moot(tmp_path, ["a", "b", "c"]), transcript, turns=4, load=_heard(heard))
    assert [r.speaker for r in transcript] == ["a", "b", "c", "a"]
    assert heard[0] == ["host: Go.", "a: a 1", "b: b 1"]


def test_a_participant_removed_since_stays_in_the_history(tmp_path: Path) -> None:
    transcript = Transcript(tmp_path / "t.jsonl")
    run(_scripted_moot(tmp_path, ["a", "b", "c"]), transcript, turns=3)
    heard: list[list[str]] = []
    run(_scripted_moot(tmp_path, ["a", "b"]), transcript, turns=5, load=_heard(heard))
    assert [r.speaker for r in transcript] == ["a", "b", "c", "a", "b"]
    assert heard[0] == ["host: Go.", "a: a 1", "b: b 1", "c: c 1"]


def test_after_a_speaker_who_has_left_the_turn_follows_the_last_one_still_there(
    tmp_path: Path,
) -> None:
    transcript = Transcript(tmp_path / "t.jsonl")
    run(_scripted_moot(tmp_path, ["a", "b", "c"]), transcript, turns=4)
    run(_scripted_moot(tmp_path, ["b", "c"]), transcript, turns=5)
    assert [r.speaker for r in transcript] == ["a", "b", "c", "a", "b"]


def test_a_reordered_moot_goes_on_in_its_new_order(tmp_path: Path) -> None:
    transcript = Transcript(tmp_path / "t.jsonl")
    run(_scripted_moot(tmp_path, ["a", "b", "c"]), transcript, turns=2)
    run(_scripted_moot(tmp_path, ["c", "b", "a"]), transcript, turns=5)
    assert [r.speaker for r in transcript] == ["a", "b", "a", "c", "b"]


def test_a_seat_lost_is_back_when_the_moot_resumes(tmp_path: Path) -> None:
    spec = _scripted_moot(tmp_path, ["a", "b"], "on_error: continue\nfailures_in_a_row: 1\n")
    transcript = Transcript(tmp_path / "t.jsonl")

    def b_fails(path: Path) -> Agent:
        return failing_loader(path) if path.name == "b.yaml" else load(path)

    first = run(spec, transcript, turns=4, load=b_fails)
    assert first.unseated == ("b",)
    outcome = run(spec, transcript, turns=6)
    records = list(transcript)
    assert [(r.speaker, r.ok) for r in records[4:]] == [("b", True), ("a", True)]
    assert outcome.unseated == ()
    assert outcome.failed == 1


def test_another_moots_transcript_is_refused(hello: Path, tmp_path: Path) -> None:
    transcript = Transcript(tmp_path / "t.jsonl")
    run(read_moot(hello), transcript, turns=1)
    other = replace(read_moot(hello), name="other")
    with pytest.raises(
        ValueError, match=r"t\.jsonl is the transcript of moot 'hello', not 'other'"
    ):
        run(other, transcript)
    assert len(list(transcript)) == 1


def test_a_transcript_that_cant_be_read_back_is_refused(hello: Path, tmp_path: Path) -> None:
    path = tmp_path / "t.jsonl"
    path.write_text("not a turn\n", encoding="utf-8")
    with pytest.raises(ValueError, match=r"t\.jsonl can't be read back"):
        run(read_moot(hello), Transcript(path))
    assert path.read_text(encoding="utf-8") == "not a turn\n"


def test_resumed_is_given_the_earlier_turns_after_opened(hello: Path, tmp_path: Path) -> None:
    transcript = Transcript(tmp_path / "t.jsonl")
    calls: list[object] = []

    def resumed(records: Sequence[Record]) -> None:
        calls.append([r.turn for r in records])

    run(read_moot(hello), transcript, turns=2, resumed=resumed)
    assert calls == []
    run(
        read_moot(hello),
        transcript,
        turns=3,
        opened=lambda: calls.append("opened"),
        resumed=resumed,
    )
    assert calls == ["opened", [1, 2]]


def test_a_moot_stopped_by_a_failed_turn_gives_that_turn_back(tmp_path: Path) -> None:
    spec = _scripted_moot(tmp_path, ["a", "b", "c"])
    transcript = Transcript(tmp_path / "t.jsonl")

    def b_fails(path: Path) -> Agent:
        return failing_loader(path) if path.name == "b.yaml" else load(path)

    assert run(spec, transcript, load=b_fails).stopped_by == "error"
    run(spec, transcript, turns=4)
    assert [(r.speaker, r.ok) for r in transcript] == [
        ("a", True),
        ("b", False),
        ("b", True),
        ("c", True),
    ]


def test_going_on_after_a_failed_turn_the_order_moves_on(tmp_path: Path) -> None:
    spec = _scripted_moot(tmp_path, ["a", "b", "c"], "on_error: continue\n")
    transcript = Transcript(tmp_path / "t.jsonl")

    def b_fails(path: Path) -> Agent:
        return failing_loader(path) if path.name == "b.yaml" else load(path)

    run(spec, transcript, turns=2, load=b_fails)
    run(spec, transcript, turns=3)
    assert [r.speaker for r in transcript] == ["a", "b", "c"]


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("trace.id", None),
        ("span.id", 7),
        ("turn", "1"),
        ("turn", True),
        ("moot", None),
        ("speaker", None),
        ("text", None),
        ("ok", "yes"),
    ],
)
def test_a_line_of_the_wrong_kinds_is_refused(
    hello: Path, tmp_path: Path, field: str, value: object
) -> None:
    import json

    good = Transcript(tmp_path / "good.jsonl")
    run(read_moot(hello), good, turns=1)
    line = json.loads((tmp_path / "good.jsonl").read_text(encoding="utf-8"))
    line[field] = value
    path = tmp_path / "t.jsonl"
    path.write_text(json.dumps(line) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match=r"t\.jsonl can't be read back"):
        run(read_moot(hello), Transcript(path))


def test_a_transcript_of_several_conversations_is_refused(hello: Path, tmp_path: Path) -> None:
    once = tmp_path / "once.jsonl"
    run(read_moot(hello), Transcript(once), turns=2)
    twice = tmp_path / "t.jsonl"
    twice.write_text(once.read_text(encoding="utf-8") * 2, encoding="utf-8")
    with pytest.raises(ValueError, match=r"t\.jsonl holds more than one conversation"):
        run(read_moot(hello), Transcript(twice))


def test_a_last_line_cut_short_is_refused_with_how_to_go_on(hello: Path, tmp_path: Path) -> None:
    path = tmp_path / "t.jsonl"
    run(read_moot(hello), Transcript(path), turns=2)
    with path.open("a", encoding="utf-8") as file:
        file.write('{"moot": "hello", "tu')
    with pytest.raises(ValueError, match=r"t\.jsonl's last line is cut short.*remove it to go on"):
        run(read_moot(hello), Transcript(path))


@pytest.mark.skipif(os.name != "posix" or os.geteuid() == 0, reason="needs POSIX permissions")
def test_a_transcript_that_cant_be_written_is_refused_before_any_turn(
    hello: Path, tmp_path: Path
) -> None:
    folder = tmp_path / "read-only"
    folder.mkdir()
    folder.chmod(0o500)
    heard: list[list[str]] = []
    try:
        with pytest.raises(PermissionError):
            run(read_moot(hello), Transcript(folder / "t.jsonl"), load=_heard(heard))
    finally:
        folder.chmod(0o700)
    assert heard == []
