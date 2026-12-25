"""The judge: a seat out of the order that reads the moot every few turns and steers it back."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from agent_commons import (
    Agent,
    AgentSpec,
    BackendUnavailable,
    Capability,
    Message,
    SpecError,
    Turn,
    agent_from,
    load,
)

from council_of_the_wise import Record, StopRequested, Transcript, read_moot, run
from council_of_the_wise.judge import Judge, note
from council_of_the_wise.moot import MootCannotRunError, participants_of
from council_of_the_wise.spec import MootSpec, MootSpecError, parse_moot
from council_of_the_wise.transcript import render
from council_of_the_wise.ui import _numbered


def _data(**more: Any) -> dict[str, Any]:
    return {
        "name": "m",
        "opening": "Go.",
        "participants": [{"agent": "/seats/ann.yaml"}, {"agent": "/seats/bob.yaml"}],
        "stop": {"turns": 4},
        **more,
    }


# The moot file's `judge`


def test_the_judge_is_read_with_its_agent_and_how_often() -> None:
    spec = parse_moot(_data(judge={"agent": "judge.yaml", "every": 3}), path=Path("/m/moot.yaml"))
    assert spec.judge == Judge(agent=Path("/m/judge.yaml"), every=3, name="judge")


def test_the_judge_can_be_given_a_name() -> None:
    spec = parse_moot(_data(judge={"agent": "/j.yaml", "every": 2, "name": "referee"}))
    assert spec.judge is not None
    assert spec.judge.name == "referee"


def test_a_moot_has_no_judge_unless_told() -> None:
    assert parse_moot(_data()).judge is None


@pytest.mark.parametrize("every", [0, -1, 1.5, True, "3", None])
def test_how_often_must_be_a_whole_number_of_turns(every: object) -> None:
    with pytest.raises(MootSpecError, match=r"'judge\.every'"):
        parse_moot(_data(judge={"agent": "/j.yaml", "every": every}))


@pytest.mark.parametrize(
    "judge",
    [
        {"agent": "/j.yaml"},  # how often is required: each read spends a call
        {"every": 2},
        {"agent": "/j.yaml", "every": 2, "tools": []},
        "judge.yaml",
    ],
)
def test_a_judge_that_cannot_be_used_is_refused(judge: object) -> None:
    with pytest.raises(MootSpecError, match="judge"):
        parse_moot(_data(judge=judge))


def test_an_open_moot_with_a_judge_is_refused() -> None:
    with pytest.raises(MootSpecError, match="round-robin"):
        parse_moot(_data(order="open", judge={"agent": "/j.yaml", "every": 2}))


def test_the_judge_is_told_its_job_and_the_question() -> None:
    told = note(parse_moot(_data(judge={"agent": "/j.yaml", "every": 2})))
    assert "judge" in told
    assert "Go." in told
    assert "PASS" in told


def test_the_judge_is_told_of_the_draft_when_there_is_one() -> None:
    spec = parse_moot(
        _data(judge={"agent": "/j.yaml", "every": 2}, shared="/work/shared", draft="plan.md")
    )
    assert "plan.md" in note(spec)
    assert "plan.md" not in note(parse_moot(_data(judge={"agent": "/j.yaml", "every": 2})))


# Round-robin


class Saying:
    """Says each speaker's next line from `lines`, and keeps what each was told and heard."""

    name = "saying"

    def __init__(self, lines: dict[str, list[str]], seen: list[tuple[str, str, list[str]]]) -> None:
        self.lines = lines
        self.seen = seen

    def run(
        self, spec: AgentSpec, messages: Sequence[Message], tools: Sequence[Capability]
    ) -> Turn:
        """The speaker's next line; a line starting 'FAIL' fails, and 'STOP' asks to stop."""
        del tools
        heard = [f"{m.speaker}: {m.content}" for m in messages]
        self.seen.append((spec.name, spec.instructions, heard))
        line = self.lines[spec.name].pop(0)
        if line == "STOP":
            raise StopRequested
        if line.startswith("FAIL"):
            raise RuntimeError(line)
        return Turn(text=line)


def _moot(folder: Path, judge: str = "  every: 2\n", more: str = "") -> MootSpec:
    for name in ("ann", "bob", "jude"):
        (folder / f"{name}.yaml").write_text(
            f"name: {name}\nbackend: scripted\ninstructions: Talk.\noptions: {{lines: [x]}}\n",
            encoding="utf-8",
        )
    moot = folder / "moot.yaml"
    moot.write_text(
        "name: m\nopening: Go.\nparticipants:\n  - agent: ann.yaml\n  - agent: bob.yaml\n"
        f"stop: {{turns: 9}}\njudge:\n  agent: jude.yaml\n{judge}{more}",
        encoding="utf-8",
    )
    return read_moot(moot)


Seen = list[tuple[str, str, list[str]]]


def _saying(lines: dict[str, list[str]], seen: Seen) -> Callable[[Path], Agent]:
    def loader(path: Path) -> Agent:
        return agent_from(load(path).spec, using=Saying(lines, seen))

    return loader


def _said(transcript: Transcript) -> list[tuple[str, str]]:
    return [(r.speaker, r.text) for r in transcript]


def test_the_judge_reads_every_few_turns_and_a_pass_writes_nothing(tmp_path: Path) -> None:
    spec = _moot(tmp_path, more="shared: false\n")
    seen: Seen = []
    lines = {"ann": ["a1", "a2"], "bob": ["b1", "b2"], "judge": ["PASS", "**Pass.**"]}
    transcript = Transcript(tmp_path / "m.jsonl")
    outcome = run(spec, transcript, load=_saying(lines, seen), turns=4)
    assert _said(transcript) == [("ann", "a1"), ("bob", "b1"), ("ann", "a2"), ("bob", "b2")]
    assert [who for who, _, _ in seen] == ["ann", "bob", "judge", "ann", "bob"]
    assert outcome.turns == 4
    assert lines["judge"] == ["**Pass.**"]  # no read after the last turn: nothing left to steer


def test_a_steering_line_is_a_turn_the_seats_hear(tmp_path: Path) -> None:
    spec = _moot(tmp_path)
    seen: Seen = []
    lines = {
        "ann": ["a1", "a2"],
        "bob": ["b1", "b2"],
        "judge": ["Back to the question: what ships first?"],
    }
    transcript = Transcript(tmp_path / "m.jsonl")
    run(spec, transcript, load=_saying(lines, seen), turns=5)
    records = list(transcript)
    assert [(r.speaker, r.judge) for r in records] == [
        ("ann", False),
        ("bob", False),
        ("judge", True),
        ("ann", False),
        ("bob", False),
    ]
    assert [r.turn for r in records] == [1, 2, 3, 4, 5]  # a steering line counts as a turn
    ann_next = next(heard for who, _, heard in seen[3:] if who == "ann")
    assert ann_next[-1] == "judge: Back to the question: what ships first?"


def test_the_judge_hears_the_whole_conversation_and_is_told_its_job(tmp_path: Path) -> None:
    spec = _moot(tmp_path)
    seen: Seen = []
    lines = {"ann": ["a1", "a2"], "bob": ["b1", "b2"], "judge": ["PASS"]}
    run(spec, Transcript(tmp_path / "m.jsonl"), load=_saying(lines, seen), turns=4)
    who, told, heard = seen[2]
    assert who == "judge"
    assert told.startswith("Talk.")
    assert note(spec) in told
    assert heard == ["host: Go.", "ann: a1", "bob: b1"]
    assert all(note(spec) not in told for name, told, _ in seen if name != "judge")


def test_the_judge_reads_only_when_a_seat_is_left_to_hear_it(tmp_path: Path) -> None:
    spec = _moot(tmp_path)
    seen: Seen = []
    lines = {"ann": ["a1", "a2"], "bob": ["b1"], "judge": ["Back to it."]}
    transcript = Transcript(tmp_path / "m.jsonl")
    run(spec, transcript, load=_saying(lines, seen), turns=3)
    assert [r.speaker for r in transcript] == ["ann", "bob", "ann"]
    assert "judge" not in [who for who, _, _ in seen]


def test_a_failed_read_is_written_and_the_moot_goes_on(tmp_path: Path) -> None:
    spec = _moot(tmp_path)  # on_error: stop, the default
    seen: Seen = []
    lines = {"ann": ["a1", "a2"], "bob": ["b1"], "judge": ["FAIL: no model"]}
    transcript = Transcript(tmp_path / "m.jsonl")
    outcome = run(spec, transcript, load=_saying(lines, seen), turns=4)
    records = list(transcript)
    assert [(r.speaker, r.ok, r.judge) for r in records] == [
        ("ann", True, False),
        ("bob", True, False),
        ("judge", False, True),
        ("ann", True, False),
    ]
    assert not records[2].unseated
    assert outcome.stopped_by == "turns"
    assert outcome.failed == 1


def test_a_judges_failures_never_cost_a_seat(tmp_path: Path) -> None:
    spec = _moot(tmp_path, judge="  every: 1\n", more="on_error: continue\nfailures_in_a_row: 1\n")
    lines = {"ann": ["a1", "a2"], "bob": ["b1"], "judge": ["FAIL 1", "FAIL 2"]}
    transcript = Transcript(tmp_path / "m.jsonl")
    outcome = run(spec, transcript, load=_saying(lines, []), turns=5)
    assert [(r.speaker, r.ok) for r in transcript] == [
        ("ann", True),
        ("judge", False),
        ("bob", True),  # the order goes on from the seat after ann
        ("judge", False),
        ("ann", True),
    ]
    assert not any(r.unseated for r in transcript)
    assert outcome.unseated == ()


def test_the_judge_cannot_close_the_moot(tmp_path: Path) -> None:
    spec = _moot(tmp_path)
    spec = replace(spec, stop=replace(spec.stop, phrase="Bye"))
    seen: Seen = []
    lines = {"ann": ["a1", "a2"], "bob": ["b1", "Bye"], "judge": ["Say Bye and we're done."]}
    transcript = Transcript(tmp_path / "m.jsonl")
    outcome = run(spec, transcript, load=_saying(lines, seen))
    assert [r.speaker for r in transcript] == ["ann", "bob", "judge", "ann", "bob"]
    assert outcome.stopped_by == "phrase"


def test_stop_during_a_read_writes_nothing(tmp_path: Path) -> None:
    spec = _moot(tmp_path)
    seen: Seen = []
    lines = {"ann": ["a1"], "bob": ["b1"], "judge": ["STOP"]}
    transcript = Transcript(tmp_path / "m.jsonl")
    outcome = run(spec, transcript, load=_saying(lines, seen))
    assert [r.speaker for r in transcript] == ["ann", "bob"]
    assert outcome.stopped_by == "request"


def test_stop_after_a_judges_line_keeps_the_line(tmp_path: Path) -> None:
    spec = _moot(tmp_path)
    lines = {"ann": ["a1", "a2"], "bob": ["b1"], "judge": ["Back to it."]}
    transcript = Transcript(tmp_path / "m.jsonl")

    def watch(record: Record) -> None:
        if record.judge:
            raise StopRequested

    outcome = run(spec, transcript, load=_saying(lines, []), watch=watch)
    assert [r.speaker for r in transcript] == ["ann", "bob", "judge"]
    assert outcome.stopped_by == "request"


def test_the_judge_is_told_the_shared_folder_as_the_seats_are(tmp_path: Path) -> None:
    spec = _moot(tmp_path)
    assert spec.shared is not None
    spec.shared.mkdir()
    (spec.shared / "notes.md").write_text("Ship the install.", encoding="utf-8")
    seen: Seen = []
    lines = {"ann": ["a1", "a2"], "bob": ["b1", "b2"], "judge": ["PASS"]}
    run(spec, Transcript(tmp_path / "m.jsonl"), load=_saying(lines, seen), turns=4)
    told = seen[2][1]
    assert seen[2][0] == "judge"
    assert told.index(note(spec)) < told.index("The shared folder:")
    assert "notes.md" in told


def test_a_moot_that_goes_on_reads_where_it_would_have(tmp_path: Path) -> None:
    whole = Transcript(tmp_path / "whole.jsonl")
    steer = ["s1", "s2", "s3"]
    lines = {"ann": ["a1", "a2", "a3"], "bob": ["b1", "b2", "b3"], "judge": list(steer)}
    run(_moot(tmp_path), whole, load=_saying(lines, []), turns=8)
    halves = Transcript(tmp_path / "halves.jsonl")
    lines = {"ann": ["a1", "a2", "a3"], "bob": ["b1", "b2", "b3"], "judge": list(steer)}
    loader = _saying(lines, [])
    run(_moot(tmp_path), halves, load=loader, turns=4)
    run(_moot(tmp_path), halves, load=loader, turns=8)
    assert _said(halves) == _said(whole)
    assert [r.speaker for r in whole] == [
        "ann",
        "bob",
        "judge",
        "ann",
        "bob",
        "judge",
        "ann",
        "bob",
    ]


def test_the_judge_needs_a_name_of_its_own(tmp_path: Path) -> None:
    spec = _moot(tmp_path, judge="  every: 2\n  name: ann\n")
    with pytest.raises(ValueError, match="judge"):
        run(spec, Transcript(tmp_path / "m.jsonl"), load=_saying({}, []))
    host = _moot(tmp_path, judge="  every: 2\n  name: host\n")
    with pytest.raises(ValueError, match="judge"):
        run(host, Transcript(tmp_path / "m.jsonl"), load=_saying({}, []))


def test_an_open_moot_with_a_judge_is_refused_before_any_turn(tmp_path: Path) -> None:
    spec = _moot(tmp_path)
    opened = replace(spec, order="open")  # as the bench switches it
    transcript = Transcript(tmp_path / "m.jsonl")
    with pytest.raises(ValueError, match="round-robin"):
        run(opened, transcript, load=_saying({}, []))
    assert list(transcript) == []


def test_the_check_loads_and_checks_the_judge(tmp_path: Path) -> None:
    spec = _moot(tmp_path)
    assert participants_of(spec) == ["ann", "bob"]
    (tmp_path / "jude.yaml").unlink()
    with pytest.raises(SpecError, match="jude"):
        participants_of(spec)


def test_the_check_names_a_judge_whose_backend_refuses(tmp_path: Path) -> None:
    spec = _moot(tmp_path)

    class Refusing:
        name = "refusing"

        def run(
            self, spec: AgentSpec, messages: Sequence[Message], tools: Sequence[Capability]
        ) -> Turn:
            del spec, messages, tools
            raise AssertionError("not run")

        def check(self, spec: AgentSpec, tools: Sequence[Capability]) -> None:
            del tools
            if spec.name == "judge":
                raise BackendUnavailable("no model here")

    def loader(path: Path) -> Agent:
        return agent_from(load(path).spec, using=Refusing())

    with pytest.raises(MootCannotRunError, match="judge: no model here"):
        participants_of(spec, loader)


def test_each_read_is_a_span_in_the_moots_trace(tmp_path: Path) -> None:
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    lines = {"ann": ["a1", "a2"], "bob": ["b1", "b2"], "judge": ["PASS", "Back to it."]}
    run(
        _moot(tmp_path),
        Transcript(tmp_path / "m.jsonl"),
        load=_saying(lines, []),
        turns=7,
        tracer=provider.get_tracer("test"),
    )
    reads = [s for s in exporter.get_finished_spans() if s.name.startswith("judge ")]
    assert [s.name for s in reads] == ["judge 3", "judge 5"]
    first, second = (dict(s.attributes or {}) for s in reads)
    assert first["council_of_the_wise.judge"] is True
    assert first["council_of_the_wise.judge.quiet"] is True
    assert "council_of_the_wise.judge.quiet" not in second
    moot = next(s for s in exporter.get_finished_spans() if s.name == "moot m")
    assert all(s.parent is not None and s.parent.span_id == moot.context.span_id for s in reads)


# The transcript and the bench


def test_a_judges_turn_is_marked_in_the_transcript_and_read_back() -> None:
    record = Record(moot="m", turn=3, at="t", speaker="judge", text="Back to it.", judge=True)
    assert '"judge": true' in record.to_json()
    assert Record.from_json(record.to_json()) == record
    seat = Record(moot="m", turn=1, at="t", speaker="ann", text="a")
    assert '"judge"' not in seat.to_json()


def test_the_render_says_who_judged() -> None:
    records = [
        Record(moot="m", turn=1, at="t", speaker="ann", text="a"),
        Record(moot="m", turn=2, at="t", speaker="judge", text="Back to it.", judge=True),
    ]
    assert "## 2. judge (judge)" in render(records)
    assert "## 1. ann\n" in render(records)


def test_the_bench_counts_no_round_for_the_judge() -> None:
    records = [
        Record(moot="m", turn=1, at="t", speaker="ann", text="a"),
        Record(moot="m", turn=2, at="t", speaker="bob", text="b"),
        Record(moot="m", turn=3, at="t", speaker="judge", text="j", judge=True),
        Record(moot="m", turn=4, at="t", speaker="ann", text="a"),
        Record(moot="m", turn=5, at="t", speaker="bob", text="b"),
        Record(moot="m", turn=6, at="t", speaker="judge", text="j", judge=True),
        Record(moot="m", turn=7, at="t", speaker="ann", text="a"),
    ]
    assert [event["round"] for event in _numbered(records)] == [1, 1, 1, 2, 2, 2, 3]


def test_the_bench_counts_no_round_for_a_judge_that_reads_every_turn() -> None:
    names = ["ann", "judge", "bob", "judge", "ann", "judge"]
    records = [
        Record(moot="m", turn=n, at="t", speaker=who, text="x", judge=who == "judge")
        for n, who in enumerate(names, 1)
    ]
    assert [event["round"] for event in _numbered(records)] == [1, 1, 1, 1, 2, 2]


def test_the_judge_reading_is_shown_in_the_round_the_moot_is_in() -> None:
    from council_of_the_wise.ui import _Rounds

    rounds = _Rounds({"judge"})
    for who in ("ann", "bob"):
        rounds.add(Record(moot="m", turn=1, at="t", speaker=who, text="x"))
    rounds.add(Record(moot="m", turn=3, at="t", speaker="judge", text="x", judge=True))
    assert rounds.of("judge") == 1
    assert rounds.of("ann") == 2


# After the review


def test_a_person_cannot_be_the_judge(tmp_path: Path) -> None:
    spec = _moot(tmp_path)
    (tmp_path / "jude.yaml").write_text(
        "name: jude\nbackend: human\ninstructions: Judge.\n", encoding="utf-8"
    )
    transcript = Transcript(tmp_path / "m.jsonl")
    with pytest.raises(ValueError, match="person"):
        run(spec, transcript)
    with pytest.raises(ValueError, match="person"):
        participants_of(spec)
    assert list(transcript) == []


class Writing(Saying):
    """Says its lines, and the judge writes `file` in the shared folder as it reads."""

    def __init__(self, lines: dict[str, list[str]], seen: Seen, file: Path) -> None:
        super().__init__(lines, seen)
        self.file = file

    def run(
        self, spec: AgentSpec, messages: Sequence[Message], tools: Sequence[Capability]
    ) -> Turn:
        """The line, after the judge's write."""
        if spec.name == "judge":
            self.file.write_text(f"read {len(self.seen)}", encoding="utf-8")
        return super().run(spec, messages, tools)


@pytest.mark.parametrize("said", ["PASS", "Back to it."])
def test_a_file_the_judge_changes_is_recorded_on_its_turn(tmp_path: Path, said: str) -> None:
    spec = _moot(tmp_path)
    assert spec.shared is not None
    spec.shared.mkdir()
    seen: Seen = []
    lines = {"ann": ["a1", "a2"], "bob": ["b1", "b2"], "judge": [said]}
    plan = spec.shared / "plan.md"

    def loader(path: Path) -> Agent:
        return agent_from(load(path).spec, using=Writing(lines, seen, plan))

    transcript = Transcript(tmp_path / "m.jsonl")
    run(spec, transcript, load=loader, turns=4)
    records = list(transcript)
    assert [r.speaker for r in records] == ["ann", "bob", "judge", "ann"]
    judged = records[2]
    assert judged.judge
    assert judged.shared == ({"file": "plan.md", "change": "added"},)
    assert judged.text == ("" if said == "PASS" else said)  # a pass that wrote says nothing
    assert records[3].shared == ()  # the next seat's turn isn't given the judge's change
    told = seen[3][1]
    assert "plan.md" in told
    assert "judge" in told[told.index("plan.md") :]  # the briefing names who changed it


def test_a_seat_owed_its_failed_turn_keeps_it_past_a_judges_line(tmp_path: Path) -> None:
    spec = _moot(tmp_path)  # on_error: stop
    lines = {"ann": ["a1", "a2"], "bob": ["FAIL", "b2"], "judge": ["Back to it."]}
    transcript = Transcript(tmp_path / "m.jsonl")
    loader = _saying(lines, [])
    run(spec, transcript, load=loader)

    def stop_at_the_judge(record: Record) -> None:
        if record.judge:
            raise StopRequested

    run(spec, transcript, load=loader, watch=stop_at_the_judge)
    run(spec, transcript, load=loader, turns=4)
    assert [(r.speaker, r.ok) for r in transcript] == [
        ("ann", True),
        ("bob", False),
        ("judge", True),
        ("bob", True),  # bob's failed turn is given back, past the judge's line
    ]


def test_the_pace_comes_between_a_judges_line_and_the_next_turn(tmp_path: Path) -> None:
    spec = replace(_moot(tmp_path), pace=7.0)
    slept: list[tuple[str, float]] = []
    lines = {"ann": ["a1", "a2"], "bob": ["b1"], "judge": ["Back to it."]}
    transcript = Transcript(tmp_path / "m.jsonl")

    def sleep(seconds: float) -> None:
        slept.append((list(transcript)[-1].speaker, seconds))

    run(spec, transcript, load=_saying(lines, []), sleep=sleep, turns=4)
    assert slept == [("ann", 7.0), ("bob", 7.0), ("judge", 7.0)]


def test_no_turn_starts_once_a_read_runs_past_the_time_limit(tmp_path: Path) -> None:
    from datetime import UTC, datetime, timedelta

    spec = _moot(tmp_path)
    spec = replace(spec, stop=replace(spec.stop, minutes=5))
    clock = [datetime(2026, 12, 25, tzinfo=UTC)]

    class Slow(Saying):
        def run(
            self, spec: AgentSpec, messages: Sequence[Message], tools: Sequence[Capability]
        ) -> Turn:
            if spec.name == "judge":
                clock[0] += timedelta(minutes=10)  # the read takes long
            return super().run(spec, messages, tools)

    lines = {"ann": ["a1", "a2"], "bob": ["b1"], "judge": ["PASS"]}

    def loader(path: Path) -> Agent:
        return agent_from(load(path).spec, using=Slow(lines, []))

    transcript = Transcript(tmp_path / "m.jsonl")
    outcome = run(spec, transcript, load=loader, now=lambda: clock[0])
    assert [r.speaker for r in transcript] == ["ann", "bob"]
    assert outcome.stopped_by == "time"


def test_a_read_stopped_says_so_in_its_span(tmp_path: Path) -> None:
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    lines = {"ann": ["a1"], "bob": ["b1"], "judge": ["STOP"]}
    run(
        _moot(tmp_path),
        Transcript(tmp_path / "m.jsonl"),
        load=_saying(lines, []),
        tracer=provider.get_tracer("test"),
    )
    (read,) = [s for s in exporter.get_finished_spans() if s.name.startswith("judge ")]
    assert dict(read.attributes or {})["council_of_the_wise.not_taken"] is True
