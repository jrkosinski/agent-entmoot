"""The blind first round: each seat answers the opening before it sees anyone else's turn."""

from __future__ import annotations

import threading
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest
from agent_commons import AgentSpec, Message

from council_of_the_wise import Record, Transcript, run
from council_of_the_wise.spec import MootSpec, MootSpecError, parse_moot
from council_of_the_wise.transcript import render
from test_open import WAIT, Brains, always

OPENING = Message("host", "Go.")


def _moot(
    tmp_path: Path,
    names: Sequence[str] = ("ann", "bob", "cy"),
    *,
    blind: bool = True,
    order: str = "round-robin",
    turns: int = 6,
    **more: Any,
) -> MootSpec:
    data: dict[str, Any] = {
        "name": "m",
        "opening": "Go.",
        "order": order,
        "participants": [{"agent": f"{n}.yaml"} for n in names],
        "stop": {"turns": turns},
        "shared": False,
        **more,
    }
    if blind:
        data["blind_first_round"] = True
    return parse_moot(data, path=tmp_path / "moot.yaml")


def _run(spec: MootSpec, brains: Brains, tmp_path: Path, **given: Any) -> list[Record]:
    transcript = Transcript(tmp_path / "t.jsonl")
    run(spec, transcript, load=brains.load, **given)
    return list(transcript)


def _named(spec: AgentSpec, messages: Sequence[Message]) -> str:
    del messages
    return f"{spec.name} here"


# The moot file


def test_a_moot_isnt_blind_unless_its_file_says_so(tmp_path: Path) -> None:
    assert _moot(tmp_path, blind=False).blind_first_round is False
    assert _moot(tmp_path).blind_first_round is True


def test_blind_first_round_must_be_true_or_false(tmp_path: Path) -> None:
    with pytest.raises(MootSpecError, match="blind_first_round"):
        _moot(tmp_path, blind=False, blind_first_round="yes")


# Round-robin


def test_each_seat_answers_the_opening_alone_then_sees_everything(tmp_path: Path) -> None:
    brains = Brains(_named)
    records = _run(_moot(tmp_path), brains, tmp_path)
    for name in ("ann", "bob", "cy"):
        first, second = brains.of(name)
        assert first.messages == (OPENING,)
        assert len(second.messages) > 1
    assert [r.blind for r in records] == [True, True, True, False, False, False]


def test_without_it_the_second_seat_sees_the_first(tmp_path: Path) -> None:
    brains = Brains(_named)
    records = _run(_moot(tmp_path, blind=False), brains, tmp_path)
    assert brains.of("bob")[0].messages == (OPENING, Message("ann", "ann here"))
    assert not any(r.blind for r in records)


def test_a_person_sees_what_has_been_said(tmp_path: Path) -> None:
    brains = Brains(_named, people=("bob",))
    records = _run(_moot(tmp_path), brains, tmp_path)
    assert brains.of("bob")[0].messages == (OPENING, Message("ann", "ann here"))
    assert [r.blind for r in records[:3]] == [True, False, True]


def test_a_seat_whose_first_turn_failed_is_blind_until_it_says_something(tmp_path: Path) -> None:
    brains: Brains

    def ann_fails_first(spec: AgentSpec, messages: Sequence[Message]) -> str:
        if spec.name == "ann" and len(brains.of("ann")) == 1:
            raise RuntimeError("ann is out of order")
        return _named(spec, messages)

    brains = Brains(ann_fails_first)
    records = _run(_moot(tmp_path, on_error="continue"), brains, tmp_path)
    assert brains.of("ann")[1].messages == (OPENING,)  # turn 4: it hasn't said anything yet
    assert [r.blind for r in records] == [True, True, True, True, False, False]


def test_the_judges_line_in_the_first_round_isnt_seen_by_a_blind_seat(tmp_path: Path) -> None:
    def judged(spec: AgentSpec, messages: Sequence[Message]) -> str:
        return "Back to it." if spec.name == "judge" else _named(spec, messages)

    brains = Brains(judged)
    spec = _moot(tmp_path, judge={"agent": "judge.yaml", "every": 1}, turns=6)
    records = _run(spec, brains, tmp_path)
    assert records[1].judge
    assert not records[1].blind
    assert brains.of("bob")[0].messages == (OPENING,)


def test_a_blind_turn_isnt_shown_the_drafts_text(tmp_path: Path) -> None:
    (tmp_path / "shared").mkdir()
    (tmp_path / "shared" / "plan.md").write_text("THE PLAN SO FAR")
    brains = Brains(_named)
    spec = _moot(tmp_path, shared="shared", draft="plan.md")
    _run(spec, brains, tmp_path)
    first, second = brains.of("ann")
    assert "THE PLAN SO FAR" not in first.instructions
    assert "Answer:" in first.instructions  # still asked for its answer, as for an unwritten one
    assert "THE PLAN SO FAR" in second.instructions


def test_the_render_marks_a_blind_turn(tmp_path: Path) -> None:
    records = _run(_moot(tmp_path, turns=4), Brains(_named), tmp_path)
    text = render(records)
    assert "## 1. ann (blind)" in text
    assert "## 4. ann\n" in text


def test_the_record_says_blind_only_when_it_was() -> None:
    blind = Record(moot="m", turn=1, at="", speaker="ann", text="x", blind=True)
    seen = Record(moot="m", turn=4, at="", speaker="ann", text="x")
    assert '"blind": true' in blind.to_json()
    assert "blind" not in seen.to_json()
    assert Record.from_json(blind.to_json()).blind is True


# Going on from the transcript


def _earlier(tmp_path: Path, *, blind: bool) -> Transcript:
    transcript = Transcript(tmp_path / "t.jsonl")
    transcript.append(Record(moot="m", turn=1, at="", speaker="ann", text="ann here", blind=blind))
    return transcript


def test_a_moot_gone_on_from_mid_round_keeps_the_round_blind(tmp_path: Path) -> None:
    brains = Brains(_named)
    transcript = _earlier(tmp_path, blind=True)
    run(_moot(tmp_path, turns=4), transcript, load=brains.load)
    records = list(transcript)
    assert brains.of("bob")[0].messages == (OPENING,)
    assert [r.blind for r in records] == [True, True, True, False]


def test_a_first_round_that_wasnt_blind_isnt_made_blind_later(tmp_path: Path) -> None:
    brains = Brains(_named)
    transcript = _earlier(tmp_path, blind=False)
    run(_moot(tmp_path, turns=3), transcript, load=brains.load)
    assert brains.of("bob")[0].messages == (OPENING, Message("ann", "ann here"))
    assert not any(r.blind for r in transcript)


# The open order


def test_in_the_open_order_a_first_reply_is_on_the_opening_alone_and_looked_at_once(
    tmp_path: Path,
) -> None:
    bob_posted = threading.Event()

    def ann_waits_for_bob(spec: AgentSpec, messages: Sequence[Message]) -> str:
        if spec.name == "ann" and len(messages) == 1:
            assert bob_posted.wait(WAIT)
        return _named(spec, messages)

    def watch(record: Record) -> None:
        if record.speaker == "bob":
            bob_posted.set()

    brains = Brains(ann_waits_for_bob)
    records = _run(
        _moot(tmp_path, ("ann", "bob"), order="open", turns=2), brains, tmp_path, watch=watch
    )
    assert [c.messages for c in brains.of("ann")] == [(OPENING,)]  # no second look at bob's
    assert all(r.blind for r in records)
    assert {r.speaker for r in records} == {"ann", "bob"}


def test_in_the_open_order_later_replies_arent_blind(tmp_path: Path) -> None:
    brains = Brains(always("noted"))
    records = _run(_moot(tmp_path, ("ann", "bob"), order="open", turns=4), brains, tmp_path)
    assert [r.blind for r in records[:2]] == [True, True]
    assert not any(r.blind for r in records[2:])


def test_in_the_open_order_a_blind_pass_answers_the_opening(tmp_path: Path) -> None:
    def ann_passes_first(spec: AgentSpec, messages: Sequence[Message]) -> str:
        if spec.name == "ann" and len(messages) == 1:
            return "PASS"
        return _named(spec, messages)

    brains = Brains(ann_passes_first)
    _run(_moot(tmp_path, ("ann", "bob"), order="open", turns=3), brains, tmp_path)
    blind_calls = [c for c in brains.of("ann") if c.messages == (OPENING,)]
    assert len(blind_calls) == 1  # asked the opening once, then it sees bob's


# After the review


def test_a_persons_turn_alone_doesnt_end_a_blind_round_gone_on(tmp_path: Path) -> None:
    brains = Brains(_named, people=("ann",))
    transcript = Transcript(tmp_path / "t.jsonl")
    transcript.append(Record(moot="m", turn=1, at="", speaker="ann", text="ann here"))
    run(_moot(tmp_path, turns=3), transcript, load=brains.load)
    assert brains.of("bob")[0].messages == (OPENING,)
    assert [r.blind for r in transcript] == [False, True, True]


def test_a_seat_that_says_nothing_has_still_answered(tmp_path: Path) -> None:
    def bob_only_acts(spec: AgentSpec, messages: Sequence[Message]) -> str:
        return "" if spec.name == "bob" else _named(spec, messages)

    brains = Brains(bob_only_acts)
    records = _run(_moot(tmp_path, turns=6), brains, tmp_path)
    assert len(brains.of("bob")[1].messages) > 1
    assert [r.blind for r in records] == [True, True, True, False, False, False]


def test_an_open_moot_gone_on_after_its_blind_round_shows_each_seat_the_others(
    tmp_path: Path,
) -> None:
    transcript = Transcript(tmp_path / "t.jsonl")
    for turn, name in ((1, "ann"), (2, "bob")):
        transcript.append(
            Record(
                moot="m", turn=turn, at="", speaker=name, text=f"{name} here", read=0, blind=True
            )
        )

    def passes_after_the_opening(spec: AgentSpec, messages: Sequence[Message]) -> str:
        del spec, messages
        return "PASS"

    brains = Brains(passes_after_the_opening)
    run(_moot(tmp_path, ("ann", "bob"), order="open", turns=4), transcript, load=brains.load)
    # bob wrote on the opening alone: it hasn't read ann's answer, and is asked to
    assert any(Message("ann", "ann here") in c.messages for c in brains.of("bob"))


def test_an_open_blind_turn_is_marked_on_its_span(tmp_path: Path) -> None:
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    spec = _moot(tmp_path, ("ann",), order="open", turns=1)
    _run(spec, Brains(_named), tmp_path, tracer=provider.get_tracer("t"))
    (turn,) = [s for s in exporter.get_finished_spans() if s.name == "turn 1"]
    assert turn.attributes is not None
    assert turn.attributes["council_of_the_wise.blind"] is True


def test_a_blind_turn_is_told_to_leave_the_draft(tmp_path: Path) -> None:
    (tmp_path / "shared").mkdir()
    (tmp_path / "shared" / "plan.md").write_text("THE PLAN SO FAR")
    brains = Brains(_named)
    _run(_moot(tmp_path, shared="shared", draft="plan.md"), brains, tmp_path)
    first, second = brains.of("ann")
    assert "Change it when" not in first.instructions
    assert "Leave it" in first.instructions
    assert "Change it when" in second.instructions
