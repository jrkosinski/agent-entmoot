"""The open order, the president and the scribe, and the time limit."""

from __future__ import annotations

import itertools
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from agent_commons import Agent, AgentSpec, Capability, Message, Turn, Usage, agent_from

from council_of_the_wise import Record, Transcript, open_order, read_moot, run
from council_of_the_wise.moot import StopRequested, seats_for
from council_of_the_wise.open_order import MOST_LOOKS, OPEN_NOTE, Door, keeps_quiet, second_look
from council_of_the_wise.roles import closes, note
from council_of_the_wise.spec import MootSpecError, parse_moot
from council_of_the_wise.transcript import render

WAIT = 5  # seconds a test's thread waits for another before it gives up


@pytest.fixture(autouse=True)
def _retry_at_once(monkeypatch: pytest.MonkeyPatch) -> None:
    """A failed call tried again at once, unless a test sets the wait itself."""
    monkeypatch.setattr(open_order, "RETRY_AFTER", 0.0)


Reply = Callable[[AgentSpec, Sequence[Message]], str]


@dataclass(frozen=True)
class Call:
    """One call a seat made: who, told what, on which messages."""

    name: str
    instructions: str
    messages: tuple[Message, ...]


@dataclass
class Brains:
    """Stand-ins for every seat's model: `reply` answers each call, and every call is kept."""

    reply: Reply
    calls: list[Call] = field(default_factory=list)
    people: tuple[str, ...] = ()
    lock: threading.Lock = field(default_factory=threading.Lock)

    def of(self, name: str) -> list[Call]:
        """The calls the seat named `name` made, in order."""
        with self.lock:
            return [c for c in self.calls if c.name == name]

    def load(self, path: Path) -> Agent:
        """A seat's agent, named for its file, a person's if it's one of `people`."""
        name = path.stem
        backend = "human" if name in self.people else "brain"
        spec = AgentSpec(name=name, instructions=f"{name}'s brief.", backend=backend)
        return agent_from(spec, using=_Brain(self))


class _Brain:
    name = "brain"

    def __init__(self, brains: Brains) -> None:
        self._brains = brains

    def run(
        self, spec: AgentSpec, messages: Sequence[Message], tools: Sequence[Capability]
    ) -> Turn:
        del tools
        with self._brains.lock:
            self._brains.calls.append(Call(spec.name, spec.instructions, tuple(messages)))
        text = self._brains.reply(spec, messages)
        return Turn(text=text, model="brain", usage=Usage(input_tokens=3, output_tokens=2))


def always(text: str) -> Reply:
    """A reply that's the same whatever it's asked."""

    def reply(spec: AgentSpec, messages: Sequence[Message]) -> str:
        del spec, messages
        return text

    return reply


def looking_again(spec: AgentSpec) -> bool:
    return "came in" in spec.instructions and "Your reply:" in spec.instructions


def draft_in(spec: AgentSpec) -> str:
    return spec.instructions.rsplit("Your reply:\n\n", 1)[1]


def _open(names: Sequence[str] = ("ann", "bob"), *, turns: int = 20, **more: Any) -> Any:
    data = {
        "name": "m",
        "opening": "Go.",
        "order": "open",
        "participants": [{"agent": f"/seats/{n}.yaml"} for n in names],
        "stop": {"turns": turns, **more.pop("stop", {})},
        **more,
    }
    return parse_moot(data)


def _run(spec: Any, brains: Brains, tmp_path: Path, **given: Any) -> tuple[Any, list[Record]]:
    transcript = given.pop("transcript", Transcript(tmp_path / "t.jsonl"))
    outcome = run(spec, transcript, load=brains.load, **given)
    return outcome, list(transcript)


def _quiet_after_first(spec: AgentSpec, messages: Sequence[Message]) -> str:
    if looking_again(spec):
        return draft_in(spec)
    return f"{spec.name} here" if len(messages) == 1 else "PASS"


# The moot file


def test_the_order_is_round_robin_unless_told_open() -> None:
    assert _open().order == "open"
    data = {"name": "m", "opening": "Go.", "participants": [{"agent": "/a.yaml"}]}
    assert parse_moot({**data, "stop": {"turns": 1}}).order == "round-robin"
    with pytest.raises(MootSpecError, match="'order' must be one of round-robin, open"):
        parse_moot({**data, "stop": {"turns": 1}, "order": "loud"})


def test_a_president_and_a_scribe_are_named_seats(tmp_path: Path) -> None:
    spec = _open(president="ann", scribe="bob", shared=str(tmp_path))
    assert (spec.president, spec.scribe) == ("ann", "bob")
    assert _open().president is None
    with pytest.raises(MootSpecError, match="'president' must name a seat"):
        _open(president="")
    with pytest.raises(MootSpecError, match="'scribe' must name a seat"):
        _open(scribe=3, shared=str(tmp_path))


def test_a_scribe_needs_a_shared_folder() -> None:
    with pytest.raises(MootSpecError, match="'scribe' keeps the shared folder"):
        _open(scribe="ann")


def test_a_role_must_be_one_of_the_participants(tmp_path: Path) -> None:
    brains = Brains(_quiet_after_first)
    with pytest.raises(ValueError, match=r"the president, 'cy', isn't one of the participants"):
        seats_for(_open(president="cy"), brains.load)
    with pytest.raises(ValueError, match="the scribe, 'cy'"):
        seats_for(_open(scribe="cy", shared=str(tmp_path)), brains.load)


@pytest.mark.parametrize("bad", [0, -1, True, "ten", float("inf"), float("nan"), 1e300, 10**400])
def test_minutes_are_a_number_above_zero(bad: object) -> None:
    with pytest.raises(MootSpecError, match=r"'stop\.minutes'"):
        _open(stop={"minutes": bad})
    assert _open(stop={"minutes": 1.5}).stop.minutes == 1.5


def test_the_example_moot_file_still_reads() -> None:
    spec = read_moot(Path(__file__).resolve().parents[1] / "examples" / "hello" / "moot.yaml")
    assert spec.order == "round-robin"
    assert spec.stop.minutes is None


# The roles


def test_the_president_is_told_its_job_and_that_only_it_closes() -> None:
    spec = _open(president="ann", stop={"phrase": "Goodbye"})
    told = note(spec, "ann")
    assert told is not None
    assert "president" in told
    assert "say Goodbye to close it; only you can" in told
    assert note(spec, "bob") is None
    assert "Goodbye" not in (note(_open(president="ann"), "ann") or "")


def test_the_scribe_is_told_to_keep_the_record(tmp_path: Path) -> None:
    spec = _open(scribe="bob", president="bob", shared=str(tmp_path))
    told = note(spec, "bob") or ""
    assert "president" in told
    assert "scribe" in told
    assert "shared folder" in told


def test_with_a_president_only_its_phrase_closes() -> None:
    spec = _open(president="ann", stop={"phrase": "Goodbye"})
    assert closes(spec, "ann", "Well, Goodbye.")
    assert not closes(spec, "bob", "Goodbye.")
    assert not closes(spec, "ann", "Not yet.")
    anyone = _open(stop={"phrase": "Goodbye"})
    assert closes(anyone, "bob", "Goodbye.")
    assert not closes(_open(), "bob", "Goodbye.")


# Round-robin, with the roles and the time limit


def test_round_robin_briefs_the_roles_each_turn(hello: Path, tmp_path: Path) -> None:
    brains = Brains(always("Fine."))
    spec = replace(read_moot(hello), president="bard", stop=replace(read_moot(hello).stop, turns=3))
    run(spec, Transcript(tmp_path / "t.jsonl"), load=brains.load)
    told = {c.name: c.instructions for c in brains.calls}
    assert "president" in told["bard"]
    assert "president" not in told["greeter"]
    assert OPEN_NOTE not in told["bard"]


def test_round_robin_ends_at_the_phrase_only_when_the_president_says_it(
    hello: Path, tmp_path: Path
) -> None:
    spec = replace(read_moot(hello), president="bard")
    transcript = Transcript(tmp_path / "t.jsonl")
    outcome = run(spec, transcript)
    assert list(transcript)[6].text.endswith("Goodbye.")  # the greeter's, which doesn't count
    assert outcome.turns == 9
    assert outcome.stopped_by == "turns"


def test_round_robin_stops_at_its_minutes(hello: Path, tmp_path: Path) -> None:
    start = datetime(2026, 12, 23, 10, 0, tzinfo=UTC)
    ticks: list[float] = []
    spec = read_moot(hello)
    spec = replace(spec, pace=1, stop=replace(spec.stop, minutes=3 / 60, phrase=None))
    outcome = run(
        spec,
        Transcript(tmp_path / "t.jsonl"),
        sleep=ticks.append,
        now=lambda: start + timedelta(seconds=len(ticks)),
    )
    assert outcome.turns == 3
    assert outcome.stopped_by == "time"


# The open order


def test_every_seat_replies_to_the_opening_at_once(tmp_path: Path) -> None:
    together = threading.Barrier(2, timeout=WAIT)

    def reply(spec: AgentSpec, messages: Sequence[Message]) -> str:
        if looking_again(spec):
            return draft_in(spec)
        if len(messages) == 1:
            together.wait()  # both in their calls at once, or this times out
            return f"{spec.name} here"
        return "PASS"

    brains = Brains(reply)
    doing: list[tuple[str, str]] = []
    outcome, records = _run(_open(), brains, tmp_path, doing=lambda n, w: doing.append((n, w)))
    assert sorted(r.text for r in records) == ["ann here", "bob here"]
    assert [r.turn for r in records] == [1, 2]
    assert [r.read for r in records] == [0, 1]  # the second had read the first, on a second look
    assert outcome.stopped_by == "quiet"
    assert outcome.turns == 2
    assert all(OPEN_NOTE in c.instructions for c in brains.calls)
    assert ("ann", "writing") in doing
    assert ("bob", "writing") in doing
    assert all(r.input_tokens % 3 == 0 and r.model == "brain" for r in records)


def test_a_seat_waits_for_someone_else_before_it_replies_again(tmp_path: Path) -> None:
    brains = Brains(_quiet_after_first)
    _, records = _run(_open(("ann",)), brains, tmp_path)
    assert [r.text for r in records] == ["ann here"]
    assert len(brains.of("ann")) == 1  # its own post is nothing new


def test_every_seat_keeping_quiet_ends_the_moot(tmp_path: Path) -> None:
    brains = Brains(always("PASS"))
    outcome, records = _run(_open(), brains, tmp_path)
    assert records == []
    assert outcome.stopped_by == "quiet"
    assert outcome.turns == 0


@pytest.mark.parametrize(
    "said",
    [
        "",
        "  ",
        "PASS",
        "pass",
        "**PASS**",
        "Pass.",
        "PASS\n\n[1 turns, $0.00, 3s]",
        "`PASS`",
        '"PASS"',
        "PASS,",
        "\u201cPASS\u201d",
    ],
)
def test_quiet_is_nothing_or_the_word_alone(said: str) -> None:
    assert keeps_quiet(said)


@pytest.mark.parametrize(
    "said",
    ["PASS on that idea", "I pass", "No.", "[draft]\nPASS it on", "No.\n\n[1 turns]", "[Agreed]"],
)
def test_quiet_is_not_a_reply_that_says_more(said: str) -> None:
    assert not keeps_quiet(said)


def _ann_first(
    bob_on_a_second_look: str, bob_first: str = "Ann's point, from bob."
) -> tuple[Reply, Callable[[Record], None]]:
    """Ann replies once bob is writing; bob's first reply is done once ann's is in."""
    ann_in, bob_writing = threading.Event(), threading.Event()

    def reply(spec: AgentSpec, messages: Sequence[Message]) -> str:
        if spec.name == "ann":
            if len(messages) > 1:
                return "PASS"
            assert bob_writing.wait(WAIT)
            return "Ann's point."
        if looking_again(spec):
            return bob_on_a_second_look
        if len(messages) == 1:
            bob_writing.set()
            assert ann_in.wait(WAIT)
            return bob_first
        return "PASS"

    def watch(record: Record) -> None:
        if record.speaker == "ann":
            ann_in.set()

    return reply, watch


def test_a_reply_crossed_by_another_gets_a_second_look_and_can_drop(tmp_path: Path) -> None:
    reply, watch = _ann_first("PASS")
    brains = Brains(reply)
    outcome, records = _run(_open(), brains, tmp_path, watch=watch)
    assert [r.speaker for r in records] == ["ann"]
    first, again = brains.of("bob")
    assert len(first.messages) == 1
    assert len(again.messages) == 2  # ann's came in
    assert second_look(1, "Ann's point, from bob.") in again.instructions
    assert outcome.stopped_by == "quiet"


def test_a_crossed_reply_can_be_rewritten(tmp_path: Path) -> None:
    reply, watch = _ann_first("Building on ann: one more thing.")
    brains = Brains(reply)
    _, records = _run(_open(), brains, tmp_path, watch=watch)
    assert [(r.speaker, r.text, r.read) for r in records] == [
        ("ann", "Ann's point.", 0),
        ("bob", "Building on ann: one more thing.", 1),
    ]
    assert records[1].input_tokens == 6  # both of bob's calls
    assert len(brains.of("ann")) == 2  # it read bob's, and kept quiet


def test_a_second_look_that_fails_posts_the_reply_as_it_stood(tmp_path: Path) -> None:
    def broken(spec: AgentSpec, messages: Sequence[Message]) -> str:
        if looking_again(spec):
            raise RuntimeError("no second look")
        return inner(spec, messages)

    inner, watch = _ann_first("unused")
    brains = Brains(broken)
    outcome, records = _run(_open(), brains, tmp_path, watch=watch)
    assert [(r.speaker, r.text, r.read, r.ok) for r in records] == [
        ("ann", "Ann's point.", 0, True),
        ("bob", "Ann's point, from bob.", 0, True),
    ]
    assert outcome.failed == 0


def test_a_reply_is_looked_at_again_at_most_so_many_times(tmp_path: Path) -> None:
    door = Door()
    posted = threading.Semaphore(0)
    said = iter(range(1, 10))

    def reply(spec: AgentSpec, messages: Sequence[Message]) -> str:
        del messages
        if spec.name != "bob":
            return "PASS"
        if len(brains.of("bob")) > MOST_LOOKS + 1:
            return "PASS"
        door.send("jo", f"jo {next(said)}")  # something new, every time bob writes
        assert posted.acquire(timeout=WAIT)
        return f"bob, draft {len(brains.of('bob'))}"

    def watch(record: Record) -> None:
        if record.speaker == "jo":
            posted.release()
        elif record.speaker == "bob":
            raise StopRequested  # at once: bob has more unread

    brains = Brains(reply, people=("jo",))
    outcome, records = _run(_open(("bob", "jo")), brains, tmp_path, watch=watch, door=door)
    texts = [(r.speaker, r.text) for r in records]
    assert texts[-1] == ("bob", f"bob, draft {MOST_LOOKS + 1}")
    assert len(brains.of("bob")) == MOST_LOOKS + 1
    assert records[-1].read == records[-3].turn  # one of jo's came in that it never read
    assert outcome.stopped_by == "request"


def test_the_turn_limit_drops_the_replies_in_progress(tmp_path: Path) -> None:
    reply, watch = _ann_first("unused")
    brains = Brains(reply)
    doing: list[tuple[str, str]] = []
    outcome, records = _run(
        _open(turns=1), brains, tmp_path, watch=watch, doing=lambda n, w: doing.append((n, w))
    )
    assert [r.speaker for r in records] == ["ann"]
    assert ("bob", "dropped") in doing
    assert outcome.stopped_by == "turns"


def test_an_open_moot_at_its_limit_takes_no_more(tmp_path: Path) -> None:
    brains = Brains(_quiet_after_first)
    transcript = Transcript(tmp_path / "t.jsonl")
    _run(_open(turns=1), brains, tmp_path, transcript=transcript)
    calls = len(brains.calls)
    outcome, records = _run(_open(turns=1), brains, tmp_path, transcript=transcript)
    assert len(records) == 1
    assert len(brains.calls) == calls
    assert outcome.stopped_by == "turns"


def test_only_the_presidents_phrase_ends_an_open_moot(tmp_path: Path) -> None:
    bob_in = threading.Event()

    def reply(spec: AgentSpec, messages: Sequence[Message]) -> str:
        if looking_again(spec):
            return draft_in(spec)
        if spec.name == "bob":
            return "Goodbye, all." if len(messages) == 1 else "PASS"
        assert bob_in.wait(WAIT)
        return "That's settled. Goodbye."

    def watch(record: Record) -> None:
        if record.speaker == "bob":
            bob_in.set()

    brains = Brains(reply)
    spec = _open(president="ann", stop={"phrase": "Goodbye"})
    outcome, records = _run(spec, brains, tmp_path, watch=watch)
    assert [r.speaker for r in records] == ["bob", "ann"]
    assert outcome.stopped_by == "phrase"
    assert "president" in brains.of("ann")[0].instructions
    assert "president" not in brains.of("bob")[0].instructions


def test_a_failure_stops_an_open_moot_by_default(tmp_path: Path) -> None:
    failed = threading.Event()

    def reply(spec: AgentSpec, messages: Sequence[Message]) -> str:
        del messages
        if spec.name == "ann":
            raise RuntimeError("ann is out of order")
        assert failed.wait(WAIT)
        return "bob here"

    def watch(record: Record) -> None:
        if not record.ok:
            failed.set()

    outcome, records = _run(_open(), Brains(reply), tmp_path, watch=watch)
    assert [(r.speaker, r.ok, r.error) for r in records] == [
        ("ann", False, "RuntimeError: ann is out of order")
    ]
    assert outcome.stopped_by == "error"
    assert outcome.failed == 1


def test_a_seat_that_keeps_failing_loses_it_under_continue(tmp_path: Path) -> None:
    def reply(spec: AgentSpec, messages: Sequence[Message]) -> str:
        del messages
        if spec.name == "ann":
            raise RuntimeError("ann is out of order")
        return "PASS"

    spec = _open(on_error="continue", failures_in_a_row=2)
    outcome, records = _run(spec, Brains(reply), tmp_path)
    assert [(r.speaker, r.ok, r.unseated) for r in records] == [
        ("ann", False, False),
        ("ann", False, True),
    ]
    assert outcome.unseated == ("ann",)
    assert outcome.stopped_by == "quiet"
    assert outcome.failed == 2


def test_every_seat_lost_ends_an_open_moot(tmp_path: Path) -> None:
    def reply(spec: AgentSpec, messages: Sequence[Message]) -> str:
        del messages
        raise RuntimeError(f"{spec.name} is out of order")

    spec = _open(("ann",), on_error="continue", failures_in_a_row=2)
    outcome, records = _run(spec, Brains(reply), tmp_path)
    assert len(records) == 2
    assert outcome.stopped_by == "failures"


def test_a_backend_asking_to_stop_stops_an_open_moot(tmp_path: Path) -> None:
    def reply(spec: AgentSpec, messages: Sequence[Message]) -> str:
        del spec, messages
        raise StopRequested

    outcome, records = _run(_open(), Brains(reply), tmp_path)
    assert records == []
    assert outcome.stopped_by == "request"


def test_a_seat_asked_to_stop_mid_reply_says_its_reply_is_dropped(tmp_path: Path) -> None:
    def reply(spec: AgentSpec, messages: Sequence[Message]) -> str:
        del spec, messages
        raise StopRequested  # as a usage limit's wait does at Stop

    doing: list[tuple[str, str]] = []
    _run(_open(), Brains(reply), tmp_path, doing=lambda n, w: doing.append((n, w)))
    writing = {name for name, what in doing if what == "writing"}
    assert writing
    assert writing == {name for name, what in doing if what == "dropped"}


def test_an_open_moot_stops_at_its_minutes(tmp_path: Path) -> None:
    start = datetime(2026, 12, 23, 10, 0, tzinfo=UTC)
    clock = iter([start, *[start + timedelta(minutes=2)] * 1000])
    brains = Brains(always("Too late."))
    outcome, records = _run(_open(stop={"minutes": 1}), brains, tmp_path, now=lambda: next(clock))
    assert records == []
    assert brains.calls == []  # no call starts once the time's up
    assert outcome.stopped_by == "time"


def test_a_person_comes_in_through_the_door(tmp_path: Path) -> None:
    door = Door()

    def reply(spec: AgentSpec, messages: Sequence[Message]) -> str:
        if looking_again(spec):
            return draft_in(spec)
        return "Hi jo." if messages[-1].speaker == "jo" else "PASS"

    def doing(name: str, what: str) -> None:
        if (name, what) == ("ann", "quiet") and not door_used:
            door_used.append(True)
            door.send("jo", "Hello, ann.")

    def watch(record: Record) -> None:
        if record.speaker == "ann":
            door.stop()

    door_used: list[bool] = []
    brains = Brains(reply, people=("jo",))
    outcome, records = _run(
        _open(("ann", "jo")), brains, tmp_path, door=door, doing=doing, watch=watch
    )
    assert [(r.speaker, r.text, r.model) for r in records] == [
        ("jo", "Hello, ann.", "human"),
        ("ann", "Hi jo.", "brain"),
    ]
    assert records[0].read is None
    assert outcome.stopped_by == "request"
    assert brains.of("jo") == []  # a person's seat makes no call


def test_a_person_with_a_seat_keeps_an_open_moot_from_ending_quiet(tmp_path: Path) -> None:
    door = Door()
    timer = threading.Timer(0.6, door.stop)
    timer.start()
    brains = Brains(always("PASS"), people=("jo",))
    outcome, records = _run(_open(("ann", "jo")), brains, tmp_path, door=door)
    timer.cancel()
    assert records == []
    assert outcome.stopped_by == "request"


def test_a_person_message_that_comes_too_late_stays_at_the_door(tmp_path: Path) -> None:
    door = Door()
    door.stop()
    door.send("jo", "Too late.")
    brains = Brains(always("PASS"), people=("jo",))
    _, records = _run(_open(("ann", "jo")), brains, tmp_path, door=door)
    assert records == []
    assert door.left() == [("jo", "Too late.")]


def test_an_open_moot_seats_a_person_only_at_the_bench(tmp_path: Path) -> None:
    brains = Brains(always("PASS"), people=("jo",))
    with pytest.raises(ValueError, match="an open moot seats a person only at the bench: jo"):
        _run(_open(("ann", "jo")), brains, tmp_path)
    assert not (tmp_path / "t.jsonl").exists()


def test_an_open_moot_goes_on_from_its_transcript(tmp_path: Path) -> None:
    transcript = Transcript(tmp_path / "t.jsonl")
    for turn, (speaker, text) in enumerate([("ann", "A."), ("bob", "B.")], 1):
        transcript.append(Record(moot="m", turn=turn, at="", speaker=speaker, text=text))

    def reply(spec: AgentSpec, messages: Sequence[Message]) -> str:
        return "A again." if spec.name == "ann" and len(messages) == 3 else "PASS"

    brains = Brains(reply)
    outcome, records = _run(_open(), brains, tmp_path, transcript=transcript)
    assert [(r.turn, r.speaker, r.text) for r in records][2:] == [(3, "ann", "A again.")]
    assert [m.content for m in brains.of("ann")[0].messages] == ["Go.", "A.", "B."]
    assert len(brains.of("bob")[0].messages) == 4  # bob had read all before ann's new one
    assert outcome.resumed_after == 2
    assert outcome.turns == 3


def test_a_quiet_seat_is_written_when_the_shared_folder_changed(tmp_path: Path) -> None:
    folder = tmp_path / "shared"
    folder.mkdir()
    (folder / "old.md").write_text("old\n", encoding="utf-8")

    ann_quiet = threading.Event()

    def reply(spec: AgentSpec, messages: Sequence[Message]) -> str:
        if spec.name == "ann" and len(messages) == 1:
            (folder / "notes.md").write_text("# Notes\n", encoding="utf-8")
            (folder / "old.md").unlink()
        elif spec.name == "bob":  # quiet after ann, or the change would be on bob's turn
            assert ann_quiet.wait(WAIT)
        return "PASS"

    def doing(name: str, what: str) -> None:
        if (name, what) == ("ann", "quiet"):
            ann_quiet.set()

    brains = Brains(reply)
    spec = _open(scribe="ann", shared=str(folder))
    outcome, records = _run(spec, brains, tmp_path, doing=doing)
    assert [(r.speaker, r.text, r.shared) for r in records] == [
        (
            "ann",
            "",
            ({"file": "notes.md", "change": "added"}, {"file": "old.md", "change": "removed"}),
        )
    ]
    assert len(brains.of("bob")) == 1  # a turn with no text is nothing new to read
    assert "scribe" in brains.of("ann")[0].instructions
    assert "The shared folder:" in brains.of("ann")[0].instructions
    assert "- old.md" in brains.of("ann")[0].instructions
    assert outcome.stopped_by == "quiet"


def test_a_turn_says_what_changed_in_the_shared_folder_since_the_turn_before(
    tmp_path: Path,
) -> None:
    folder = tmp_path / "shared"
    folder.mkdir()
    bob_writing = threading.Event()

    def reply(spec: AgentSpec, messages: Sequence[Message]) -> str:
        if spec.name == "ann":
            if len(messages) == 1:
                assert bob_writing.wait(WAIT)
                return "Ann here."
            return "PASS"
        if len(messages) == 1:
            (folder / "notes.md").write_text("# Notes\n", encoding="utf-8")
            bob_writing.set()
            assert ann_in.wait(WAIT)
            return "PASS"
        return "PASS"

    ann_in = threading.Event()

    def watch(record: Record) -> None:
        if record.speaker == "ann":
            ann_in.set()

    brains = Brains(reply)
    _, records = _run(_open(shared=str(folder)), brains, tmp_path, watch=watch)
    assert [(r.speaker, r.text, r.shared) for r in records] == [
        ("ann", "Ann here.", ({"file": "notes.md", "change": "added"},))
    ]  # bob's doing, kept quiet after ann's turn showed it
    assert bob_after_turn_1(brains) == "- notes.md, last changed by turn 1"


def bob_after_turn_1(brains: Brains) -> str:
    """The line on notes.md bob was briefed with on its second look, once ann's turn was in."""
    later = [c for c in brains.of("bob") if any(m.speaker == "ann" for m in c.messages)]
    return next(line for line in later[0].instructions.splitlines() if "notes.md" in line)


def test_a_fault_in_a_seats_thread_is_raised(tmp_path: Path) -> None:
    class Broken(Transcript):
        def append(self, record: Record) -> None:
            del record
            raise OSError("disk full")

    with pytest.raises(OSError, match="disk full"):
        _run(_open(), Brains(_quiet_after_first), tmp_path, transcript=Broken(tmp_path / "t"))


# The transcript


def test_how_far_a_writer_read_is_kept_only_when_known() -> None:
    plain = Record(moot="m", turn=2, at="t", speaker="ann", text="Hi.")
    assert "read" not in plain.to_json()
    read = replace(plain, read=1)
    assert '"read": 1' in read.to_json()
    assert Record.from_json(read.to_json()) == read
    assert "*t, read to turn 1*" in render([read])
    assert "*t*" in render([plain])


# The command


def _scripted_open(folder: Path, *, person: bool = False) -> Path:
    for name, said in (("ann", "Ann's piece."), ("bob", "Bob's piece.")):
        (folder / f"{name}.yaml").write_text(
            f"name: {name}\nbackend: scripted\ninstructions: Talk.\n"
            f'options: {{lines: ["{said}", {", ".join(["PASS"] * 9)}]}}\n',
            encoding="utf-8",
        )
    seated = "  - agent: ann.yaml\n  - agent: bob.yaml\n"
    if person:
        (folder / "you.yaml").write_text(
            "name: you\nbackend: human\ninstructions: Ask.\n", encoding="utf-8"
        )
        seated += "  - agent: you.yaml\n"
    moot = folder / "moot.yaml"
    moot.write_text(
        f"name: m\nopening: Go.\norder: open\nstop: {{turns: 9}}\nparticipants:\n{seated}",
        encoding="utf-8",
    )
    return moot


def test_the_command_runs_an_open_moot(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from council_of_the_wise.cli import main

    assert main(["run", str(_scripted_open(tmp_path))]) == 0
    out, err = capsys.readouterr()
    assert "Ann's piece." in out
    assert "Bob's piece." in out
    assert "stopped by quiet" in err
    assert main(["check", str(_scripted_open(tmp_path))]) == 0
    assert "; open, pace 0s" in capsys.readouterr().out


def test_the_command_refuses_an_open_moot_with_a_person(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from council_of_the_wise.cli import main

    assert main(["run", str(_scripted_open(tmp_path, person=True))]) == 1
    assert "an open moot seats a person only at the bench: you" in capsys.readouterr().err


# After the review


def test_a_reply_done_just_after_stop_is_dropped(tmp_path: Path) -> None:
    door = Door()

    def reply(spec: AgentSpec, messages: Sequence[Message]) -> str:
        del spec, messages
        door.stop()  # Stop, as the reply is done: before the moot's own thread looks
        return "Too late."

    doing: list[tuple[str, str]] = []
    brains = Brains(reply, people=("jo",))
    outcome, records = _run(
        _open(("ann", "jo")), brains, tmp_path, door=door, doing=lambda n, w: doing.append((n, w))
    )
    assert records == []
    assert ("ann", "dropped") in doing
    assert outcome.stopped_by == "request"


def test_a_reply_done_just_after_the_time_is_up_is_dropped(tmp_path: Path) -> None:
    start = datetime(2026, 12, 23, 10, 0, tzinfo=UTC)
    late: list[bool] = []

    def reply(spec: AgentSpec, messages: Sequence[Message]) -> str:
        del spec, messages
        late.append(True)  # the time's up as the reply is done
        return "Too late."

    outcome, records = _run(
        _open(("ann",), stop={"minutes": 1}),
        Brains(reply),
        tmp_path,
        now=lambda: start + timedelta(minutes=2 if late else 0),
    )
    assert records == []
    assert outcome.stopped_by == "time"


def test_a_resting_seat_does_not_hold_up_the_end(tmp_path: Path) -> None:
    def reply(spec: AgentSpec, messages: Sequence[Message]) -> str:
        if looking_again(spec):
            return draft_in(spec)
        if spec.name == "ann":
            return "Ann here." if len(messages) == 1 else "PASS"
        return "Goodbye." if any(m.speaker == "ann" for m in messages) else "PASS"

    began = time.monotonic()
    outcome, _ = _run(_open(pace=60, stop={"phrase": "Goodbye"}), Brains(reply), tmp_path)
    assert outcome.stopped_by == "phrase"
    assert time.monotonic() - began < WAIT  # ann rests a minute after posting, and isn't waited for


def test_a_failed_call_waits_before_it_is_tried_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(open_order, "RETRY_AFTER", 0.3)
    tried: list[float] = []

    def reply(spec: AgentSpec, messages: Sequence[Message]) -> str:
        del spec, messages
        tried.append(time.monotonic())
        raise RuntimeError("starting up")

    _run(_open(("ann",), on_error="continue", failures_in_a_row=3), Brains(reply), tmp_path)
    assert len(tried) == 3
    assert all(b - a >= 0.3 for a, b in itertools.pairwise(tried))


def test_a_message_handed_back_comes_out_first() -> None:
    door = Door()
    door.send("jo", "A")
    door.send("jo", "B")
    taken = door.take(0)
    assert taken == ("jo", "A")
    door.hand_back(taken)
    assert door.left() == [("jo", "A"), ("jo", "B")]


def test_a_person_who_left_is_not_waited_on(tmp_path: Path) -> None:
    door = Door()
    door.leave("jo")
    brains = Brains(always("PASS"), people=("jo",))
    outcome, _ = _run(_open(("ann", "jo")), brains, tmp_path, door=door)
    assert outcome.stopped_by == "quiet"


# Finishing: how an open moot ends when the bench switches it to round-robin


def test_finishing_posts_the_reply_in_progress_and_starts_no_more(tmp_path: Path) -> None:
    door = Door()

    def reply(spec: AgentSpec, messages: Sequence[Message]) -> str:
        del spec, messages
        door.finish()  # asked while the reply is being written
        return "Ann's point."

    brains = Brains(reply, people=("jo",))
    outcome, records = _run(_open(("ann", "jo")), brains, tmp_path, door=door)
    assert [(r.speaker, r.text) for r in records] == [("ann", "Ann's point.")]
    assert len(brains.of("ann")) == 1
    assert outcome.stopped_by == "request"


def test_finishing_takes_no_second_look(tmp_path: Path) -> None:
    door = Door()
    ann_posted = threading.Event()

    def reply(spec: AgentSpec, messages: Sequence[Message]) -> str:
        del messages
        if spec.name == "ann":
            return "Ann first."
        assert ann_posted.wait(WAIT)  # bob's reply is crossed by ann's
        door.finish()
        return "Bob's point."

    def watch(record: Record) -> None:
        if record.speaker == "ann":
            ann_posted.set()

    brains = Brains(reply, people=("jo",))
    outcome, records = _run(_open(("ann", "bob", "jo")), brains, tmp_path, door=door, watch=watch)
    assert sorted(r.text for r in records) == ["Ann first.", "Bob's point."]
    assert len(brains.of("bob")) == 1  # posted as it stood
    assert len(brains.of("ann")) == 1  # due again once bob posted, and didn't start
    assert outcome.stopped_by == "request"


def test_a_message_sent_while_finishing_is_handed_back(tmp_path: Path) -> None:
    door = Door()

    def reply(spec: AgentSpec, messages: Sequence[Message]) -> str:
        del spec, messages
        door.finish()
        door.send("jo", "Wait for me.")
        return "Ann."

    _, records = _run(_open(("ann", "jo")), Brains(reply, people=("jo",)), tmp_path, door=door)
    assert [r.speaker for r in records] == ["ann"]
    assert door.left() == [("jo", "Wait for me.")]  # for the bench, to go in at jo's next turn


def test_finishing_does_not_wait_out_a_seats_rest(tmp_path: Path) -> None:
    door = Door()

    def reply(spec: AgentSpec, messages: Sequence[Message]) -> str:
        del spec, messages
        door.finish()
        return "Ann."

    began = time.monotonic()
    _run(_open(("ann", "jo"), pace=60), Brains(reply, people=("jo",)), tmp_path, door=door)
    assert time.monotonic() - began < WAIT


def test_stop_while_finishing_drops_the_reply(tmp_path: Path) -> None:
    door = Door()

    def reply(spec: AgentSpec, messages: Sequence[Message]) -> str:
        del spec, messages
        door.finish()
        door.stop()  # Stop wins: the reply is dropped, as at any Stop
        return "Ann."

    outcome, records = _run(
        _open(("ann", "jo")), Brains(reply, people=("jo",)), tmp_path, door=door
    )
    assert records == []
    assert outcome.stopped_by == "request"


def test_the_moots_span_names_its_order(tmp_path: Path) -> None:
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    _run(_open(("ann",), turns=1), Brains(always("Hi.")), tmp_path, tracer=provider.get_tracer("t"))
    (moot,) = [s for s in exporter.get_finished_spans() if s.name == "moot m"]
    assert moot.attributes is not None
    assert moot.attributes["council_of_the_wise.order"] == "open"


def test_a_message_waiting_while_finishing_does_not_spin(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    door = Door()
    handed_back = 0
    hand_back = Door.hand_back

    def counted(self: Door, item: tuple[str, str]) -> None:
        nonlocal handed_back
        handed_back += 1
        hand_back(self, item)

    monkeypatch.setattr(Door, "hand_back", counted)

    def reply(spec: AgentSpec, messages: Sequence[Message]) -> str:
        del spec, messages
        door.finish()
        door.send("jo", "Wait for me.")
        time.sleep(0.5)  # a slow reply, still being written
        return "Ann."

    _run(_open(("ann", "jo")), Brains(reply, people=("jo",)), tmp_path, door=door)
    assert handed_back <= 2
    assert door.left() == [("jo", "Wait for me.")]
