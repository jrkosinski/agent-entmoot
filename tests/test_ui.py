"""The bench: a local page that runs a moot, shows its turns and seats a person."""

from __future__ import annotations

import contextlib
import http.client
import json
import re
import threading
import time
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import unquote
from zoneinfo import ZoneInfo

import agent_commons
import pytest
from agent_commons.registry import TurnFailed
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from council_of_the_wise import avatars, moot, ui
from council_of_the_wise.cli import main
from council_of_the_wise.transcript import Record

Event = dict[str, Any]


def _write(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8")
    return path


@pytest.fixture
def with_you(tmp_path: Path) -> Path:
    """A moot of two scripted agents and a person, who has a wait of their own."""
    _write(
        tmp_path / "builder.yaml",
        "name: builder\nbackend: scripted\ninstructions: Build.\n"
        "options: {lines: ['Ship it.', 'Ship it again.', 'Done.']}\n",
    )
    _write(
        tmp_path / "skeptic.yaml",
        "name: skeptic\nbackend: scripted\ninstructions: Doubt.\n"
        "options: {lines: ['Prove it.', 'Still no.', 'Fine.']}\n",
    )
    _write(
        tmp_path / "you.yaml",
        "name: guest\nbackend: human\ninstructions: Push them on cost.\noptions: {wait: 30}\n",
    )
    return _write(
        tmp_path / "moot.yaml",
        "name: with-you\nopening: What next?\npace: 0\nstop: {turns: 6}\non_error: continue\n"
        "participants:\n  - agent: builder.yaml\n  - agent: skeptic.yaml\n  - agent: you.yaml\n",
    )


def _events(bench: ui.Bench) -> list[Event]:
    return bench.events()


def _until(bench: ui.Bench, found: Callable[[list[Event]], bool], within: float = 5) -> list[Event]:
    """The bench's events once `found` holds of them; fails the test if it doesn't in time."""
    end = time.monotonic() + within
    while time.monotonic() < end:
        events = _events(bench)
        if found(events):
            return events
        time.sleep(0.01)
    raise AssertionError(f"not in time; the events: {_events(bench)}")


def _kinds(events: list[Event]) -> list[str]:
    return [e["kind"] for e in events]


def _asked(events: list[Event]) -> bool:
    return any(e["kind"] == "asking" for e in events)


def _over(events: list[Event]) -> bool:
    return any(e["kind"] in {"ended", "stopped", "refused", "failed"} for e in events)


def _turns(events: list[Event]) -> list[Event]:
    return [e["record"] for e in events if e["kind"] == "turn"]


@pytest.fixture
def bench() -> Iterator[ui.Bench]:
    held = ui.Bench()
    yield held
    held.stop()
    held.join(5)


def test_loading_a_moot_shows_who_is_in_it(bench: ui.Bench, with_you: Path) -> None:
    assert bench.load(str(with_you)) is None
    (loaded,) = _events(bench)
    assert loaded["kind"] == "loaded"
    assert loaded["moot"] == "with-you"
    assert loaded["opening"] == "What next?"
    assert loaded["participants"] == [
        {"name": "builder", "person": False},
        {"name": "skeptic", "person": False},
        {"name": "guest", "person": True, "brief": "Push them on cost.", "wait": 30},
    ]
    assert loaded["turns"] == []
    assert loaded["transcript"] == str(with_you.parent / "with-you.jsonl")


def test_loading_a_moot_shows_the_turns_its_transcript_holds(
    bench: ui.Bench, hello_copy: Path
) -> None:
    bench.start(str(hello_copy))
    _until(bench, _over)
    bench.join(5)
    bench.load(str(hello_copy))
    loaded = _events(bench)[-1]
    assert [t["speaker"] for t in loaded["turns"]][:3] == ["greeter", "skeptic", "bard"]
    assert "ended at its phrase" in loaded["going_on"]


def test_loading_a_moot_gives_every_seat_and_the_host_an_avatar(
    bench: ui.Bench, with_you: Path
) -> None:
    bench.load(str(with_you))
    (loaded,) = _events(bench)
    assert set(loaded["avatars"]) == {"builder", "skeptic", "guest", "host"}
    assert loaded["avatars"]["builder"] == avatars.data_uri("builder")


def test_a_loaded_moot_gives_its_earlier_speakers_avatars(
    bench: ui.Bench, hello_copy: Path
) -> None:
    bench.start(str(hello_copy))
    _until(bench, _over)
    bench.join(5)
    bench.load(str(hello_copy))
    loaded = _events(bench)[-1]
    assert {t["speaker"] for t in loaded["turns"]} <= set(loaded["avatars"])


def test_a_run_going_on_gives_its_earlier_speakers_avatars(bench: ui.Bench, with_you: Path) -> None:
    bench.start(str(with_you), pace=30)
    _until(bench, lambda es: len(_turns(es)) == 1)
    bench.stop()
    _until(bench, _over)
    bench.join(5)
    bench.start(str(with_you), turns=1)
    events = _until(bench, lambda es: "earlier" in _kinds(es))
    (earlier,) = [e for e in events if e["kind"] == "earlier"]
    assert {t["speaker"] for t in earlier["turns"]} == set(earlier["avatars"])
    bench.stop()
    _until(bench, _over)


def test_opening_a_transcript_gives_its_speakers_avatars(bench: ui.Bench, hello_copy: Path) -> None:
    bench.start(str(hello_copy))
    _until(bench, _over)
    bench.join(5)
    bench.load(str(hello_copy.parent / "hello.jsonl"))
    opened = _events(bench)[-1]
    assert set(opened["avatars"]) == {t["speaker"] for t in opened["turns"]}
    assert opened["avatars"]["greeter"] == avatars.data_uri("greeter")


def test_a_transcript_whose_speaker_is_not_a_name_still_opens(
    bench: ui.Bench, tmp_path: Path
) -> None:
    transcript = _write(
        tmp_path / "odd.jsonl",
        '{"moot": "m", "turn": 1, "at": "x", "speaker": null, "text": "hi"}\n'
        '{"moot": "m", "turn": 2, "at": "x", "speaker": 7, "text": "hey"}\n'
        '{"moot": "m", "turn": 3, "at": "x", "speaker": "ann", "text": "yo"}\n',
    )
    assert bench.load(str(transcript)) is None
    opened = _events(bench)[-1]
    assert [t["text"] for t in opened["turns"]] == ["hi", "hey", "yo"]
    assert set(opened["avatars"]) == {"ann"}


def test_loading_refuses_a_moot_that_cannot_run(bench: ui.Bench, tmp_path: Path) -> None:
    moot = _write(
        tmp_path / "moot.yaml",
        "name: m\nopening: x\nparticipants: [{agent: missing.yaml}]\nstop: {turns: 1}\n",
    )
    refusal = bench.load(str(moot))
    assert refusal is not None
    assert "missing.yaml" in refusal
    assert _events(bench)[-1] == {"kind": "refused", "error": refusal}


def test_loading_refuses_a_person_with_a_bad_wait(bench: ui.Bench, with_you: Path) -> None:
    _write(
        with_you.parent / "you.yaml",
        "name: guest\nbackend: human\ninstructions: x\noptions: {wait: -1}\n",
    )
    refusal = bench.load(str(with_you))
    assert refusal is not None
    assert "guest: 'options.wait' is a number of seconds above zero" in refusal


def test_loading_refuses_an_option_a_person_does_not_take(bench: ui.Bench, with_you: Path) -> None:
    _write(
        with_you.parent / "you.yaml",
        "name: guest\nbackend: human\ninstructions: x\noptions: {colour: red}\n",
    )
    refusal = bench.load(str(with_you))
    assert refusal is not None
    assert "guest: unknown option 'colour'" in refusal


def test_a_person_at_the_page_is_not_refused_for_want_of_a_terminal(
    bench: ui.Bench, with_you: Path
) -> None:
    # The terminal's backend refuses when standard input isn't one, as under pytest.
    assert main(["check", str(with_you)]) == 1
    assert bench.load(str(with_you)) is None


def test_opening_a_transcript_reads_its_turns(bench: ui.Bench, hello_copy: Path) -> None:
    bench.start(str(hello_copy))
    _until(bench, _over)
    bench.join(5)
    transcript = hello_copy.parent / "hello.jsonl"
    assert bench.load(str(transcript)) is None
    opened = _events(bench)[-1]
    assert opened["kind"] == "transcript"
    assert opened["path"] == str(transcript)
    assert opened["turns"][0]["text"] == "Hello, everyone."


def test_opening_a_transcript_refuses_one_that_cannot_be_read(
    bench: ui.Bench, tmp_path: Path
) -> None:
    bad = _write(tmp_path / "bad.jsonl", "not json\n")
    refusal = bench.load(str(bad))
    assert refusal is not None
    assert "line 1" in refusal


def test_loading_a_file_that_is_not_there(bench: ui.Bench, tmp_path: Path) -> None:
    refusal = bench.load(str(tmp_path / "nowhere.yaml"))
    assert refusal is not None


def test_a_run_shows_each_turn_as_it_is_taken(bench: ui.Bench, hello_copy: Path) -> None:
    assert bench.start(str(hello_copy)) is None
    events = _until(bench, _over)
    kinds = _kinds(events)
    assert kinds[0] == "opened"
    assert kinds[-1] == "ended"
    assert events[-1]["summary"].startswith("7 turns, 0 failed, stopped by phrase")
    turns = _turns(events)
    assert [t["turn"] for t in turns] == list(range(1, 8))
    assert turns[0] == {**turns[0], "speaker": "greeter", "text": "Hello, everyone.", "ok": True}
    # each agent's turn is announced before it's taken
    first = kinds.index("turn")
    assert events[first - 1] == {"kind": "speaking", "name": "greeter", "round": 1}
    lines = (hello_copy.parent / "hello.jsonl").read_text(encoding="utf-8").splitlines()
    assert [Record.from_json(line).turn for line in lines] == list(range(1, 8))


def test_a_run_can_take_fewer_turns_and_another_pace(bench: ui.Bench, hello_copy: Path) -> None:
    assert bench.start(str(hello_copy), turns=2, pace=0) is None
    events = _until(bench, _over)
    assert [t["turn"] for t in _turns(events)] == [1, 2]


# The order, chosen at Start or switched during a run


def _opened(events: list[Event]) -> list[Event]:
    return [e for e in events if e["kind"] == "opened"]


def test_start_takes_an_order_over_the_moot_files(bench: ui.Bench, with_you: Path) -> None:
    written = with_you.read_text(encoding="utf-8")
    assert bench.start(str(with_you), order="open") is None
    (opened,) = _opened(_until(bench, lambda es: bool(_opened(es))))
    assert opened["order"] == "open"
    bench.stop()
    _until(bench, _over)
    assert with_you.read_text(encoding="utf-8") == written  # the run's, not the file's


# The turn limit, for the count of rounds and turns the page keeps


def test_a_loaded_moot_says_its_turn_limit(bench: ui.Bench, with_you: Path) -> None:
    assert bench.load(str(with_you)) is None
    (loaded,) = _events(bench)
    assert loaded["limit"] == 6


def test_a_run_says_its_own_turn_limit(bench: ui.Bench, with_you: Path) -> None:
    assert bench.start(str(with_you), turns=4, pace=30) is None
    (opened,) = _opened(_until(bench, lambda es: bool(_opened(es))))
    assert opened["limit"] == 4  # the Turns box's, over the moot file's
    bench.stop()
    _until(bench, _over)


def test_a_run_without_a_turn_count_says_the_moot_files(bench: ui.Bench, with_you: Path) -> None:
    assert bench.start(str(with_you), pace=30) is None
    (opened,) = _opened(_until(bench, lambda es: bool(_opened(es))))
    assert opened["limit"] == 6
    bench.stop()
    _until(bench, _over)


def test_a_switch_keeps_the_runs_turn_limit(bench: ui.Bench, with_you: Path) -> None:
    bench.start(str(with_you), turns=5, pace=30)
    _until(bench, lambda es: len(_turns(es)) == 1)
    assert bench.switch("open") is None
    events = _until(bench, lambda es: "switched" in _kinds(es))
    assert [e["limit"] for e in _opened(events)] == [5]
    bench.stop()
    _until(bench, _over)


# Rounds: a seat that speaks again starts the next, unless it's taking back the turn it failed


def _record(turn: int, speaker: str, ok: bool = True) -> Record:
    return Record("hello", turn, "2026-12-23T10:00:00+00:00", speaker, "x" if ok else "", ok=ok)


def _rounds_of(*turns: tuple[str, bool]) -> list[int]:
    rounds = ui._Rounds()
    return [rounds.add(_record(n, who, ok)) for n, (who, ok) in enumerate(turns, 1)]


def test_a_round_is_a_turn_for_each_seat() -> None:
    said = [(who, True) for who in "abcabca"]
    assert _rounds_of(*said) == [1, 1, 1, 2, 2, 2, 3]


def test_a_failed_turn_given_back_stays_in_its_round() -> None:
    # under on_error: stop, b's failed turn is b's again when the moot goes on
    said = [("a", True), ("b", False), ("b", True), ("c", True), ("a", True)]
    assert _rounds_of(*said) == [1, 1, 1, 1, 2]


def test_a_failed_turn_passed_over_is_still_its_seats() -> None:
    said = [("a", True), ("b", False), ("c", True), ("a", True), ("b", True)]
    assert _rounds_of(*said) == [1, 1, 1, 2, 2]


def test_a_round_shrinks_with_the_seats() -> None:
    said = [(who, True) for who in "abcaca"]
    assert _rounds_of(*said) == [1, 1, 1, 2, 2, 3]


def test_the_next_turns_round_is_known_before_it_is_taken() -> None:
    rounds = ui._Rounds()
    assert rounds.of("a") == 1
    rounds.add(_record(1, "a"))
    assert rounds.of("b") == 1
    assert rounds.of("a") == 2
    assert rounds.add(_record(2, "b")) == 1  # of() didn't count a turn


def test_a_loaded_moot_numbers_its_turns_rounds(bench: ui.Bench, hello_copy: Path) -> None:
    lines = [_record(1, "greeter"), _record(2, "skeptic", ok=False)]
    (hello_copy.parent / "hello.jsonl").write_text(
        "".join(r.to_json() + "\n" for r in lines), encoding="utf-8"
    )
    assert bench.load(str(hello_copy)) is None
    (loaded,) = _events(bench)
    assert [t["round"] for t in loaded["turns"]] == [1, 1]


def test_a_run_says_each_turns_round_and_the_next_ones(bench: ui.Bench, hello_copy: Path) -> None:
    lines = [_record(1, "greeter"), _record(2, "skeptic", ok=False)]
    (hello_copy.parent / "hello.jsonl").write_text(
        "".join(r.to_json() + "\n" for r in lines), encoding="utf-8"
    )
    assert bench.start(str(hello_copy)) is None
    events = _until(bench, _over)
    (earlier,) = [e for e in events if e["kind"] == "earlier"]
    assert [t["round"] for t in earlier["turns"]] == [1, 1]
    taken = [(t["speaker"], t["round"]) for t in _turns(events)]
    assert taken[:3] == [("skeptic", 1), ("bard", 1), ("greeter", 2)]
    speaking = [(e["name"], e["round"]) for e in events if e["kind"] == "speaking"]
    assert speaking[:3] == taken[:3]


def test_a_transcript_read_numbers_its_turns_rounds(bench: ui.Bench, hello_copy: Path) -> None:
    lines = [_record(1, "a"), _record(2, "b"), _record(3, "a")]
    path = hello_copy.parent / "read.jsonl"
    path.write_text("".join(r.to_json() + "\n" for r in lines), encoding="utf-8")
    assert bench.load(str(path)) is None
    (shown,) = _events(bench)
    assert [t["round"] for t in shown["turns"]] == [1, 1, 2]


def test_start_refuses_an_order_it_does_not_know(bench: ui.Bench, with_you: Path) -> None:
    assert bench.start(str(with_you), order="loud") == "order is round-robin or open"
    assert not bench.running


def test_switching_needs_a_moot_running_and_an_order(bench: ui.Bench, with_you: Path) -> None:
    assert bench.switch("open") == "no moot is running; an order for the next run goes with Start"
    bench.start(str(with_you), pace=30)
    _until(bench, lambda es: len(_turns(es)) == 1)
    assert bench.switch("loud") == "order is round-robin or open"
    bench.stop()
    _until(bench, _over)


def test_a_moot_with_a_judge_is_not_switched_to_open(
    bench: ui.Bench, with_you: Path, tmp_path: Path
) -> None:
    from council_of_the_wise.spec import JUDGE_OPEN

    _write(
        tmp_path / "jude.yaml",
        "name: jude\nbackend: scripted\ninstructions: x\noptions: {lines: [PASS, PASS]}\n",
    )
    _write(with_you, with_you.read_text(encoding="utf-8") + "judge: {agent: jude.yaml, every: 2}\n")
    bench.start(str(with_you), pace=30)
    _until(bench, lambda es: len(_turns(es)) == 1)
    assert bench.switch("open") == JUDGE_OPEN
    assert "switching" not in _kinds(_events(bench))
    assert bench.running
    bench.stop()
    over = _until(bench, _over)
    assert over[-1]["kind"] == "stopped"


def test_switching_to_the_order_it_has_changes_nothing(bench: ui.Bench, with_you: Path) -> None:
    bench.start(str(with_you), pace=30)
    _until(bench, lambda es: len(_turns(es)) == 1)
    assert bench.switch("round-robin") is None
    assert bench.switch(None) is None  # the moot file's, which it has
    assert "switching" not in _kinds(_events(bench))
    bench.stop()
    _until(bench, _over)


def test_round_robin_switched_to_open_goes_on_from_the_transcript(
    bench: ui.Bench, with_you: Path
) -> None:
    bench.start(str(with_you), pace=30)
    _until(bench, lambda es: len(_turns(es)) == 1)
    assert bench.switch("open") is None
    events = _until(bench, lambda es: "switched" in _kinds(es))
    assert {"kind": "switched", "order": "open"} in events
    assert [e["order"] for e in _opened(events)] == ["open"]
    switching = [e for e in _events(bench) if e["kind"] == "switching"]
    assert switching == []  # the page was drawn afresh for the new run, then told
    events = _until(bench, lambda es: len(_turns(es)) >= 2)
    (earlier,) = [e for e in events if e["kind"] == "earlier"]
    numbers = [t["turn"] for t in earlier["turns"] + _turns(events)]
    assert numbers == list(range(1, len(numbers) + 1))  # numbered on from the transcript
    assert numbers[0] == 1
    bench.stop()
    over = _until(bench, _over)
    assert over[-1]["kind"] == "stopped"
    assert [e["order"] for e in _opened(over)] == ["open"]


def test_open_switched_to_round_robin_goes_on_in_turn(bench: ui.Bench, with_you: Path) -> None:
    bench.start(str(with_you), order="open", turns=20, pace=30)
    _until(bench, lambda es: len(_turns(es)) >= 1)
    assert bench.switch("round-robin") is None
    events = _until(bench, lambda es: "switched" in _kinds(es))
    assert {"kind": "switched", "order": "round-robin"} in events
    assert [e["order"] for e in _opened(events)] == ["round-robin"]
    bench.stop()
    assert _until(bench, _over)[-1]["kind"] == "stopped"


def test_a_message_sent_while_open_finishes_goes_in_at_the_persons_turn(
    bench: ui.Bench, with_you: Path
) -> None:
    bench.start(str(with_you), order="open", turns=20, pace=0.3)
    _until(bench, lambda es: len(_turns(es)) >= 1)
    assert bench.switch("round-robin") is None
    assert bench.send("guest", "Hold on.") is None
    events = _until(
        bench, lambda es: any(t["speaker"] == "guest" and t["ok"] for t in _turns(es)), within=10
    )
    (said,) = [t["text"] for t in _turns(events) if t["speaker"] == "guest"]
    assert said == "Hold on."
    bench.stop()
    _until(bench, _over)


def test_a_person_who_left_is_out_of_the_run_after_a_switch(
    bench: ui.Bench, with_you: Path
) -> None:
    _write(with_you, with_you.read_text(encoding="utf-8").replace("on_error: continue\n", ""))
    bench.start(str(with_you), order="open", turns=12, pace=0.3)
    _until(bench, lambda es: len(_turns(es)) >= 1)
    assert bench.leave("guest") is None
    assert bench.switch("round-robin") is None
    _until(bench, lambda es: "switched" in _kinds(es))
    events = _until(bench, lambda es: len(_turns(es)) >= 3 or _over(es), within=10)
    assert [p["name"] for p in _opened(events)[0]["participants"]] == ["builder", "skeptic"]
    assert all(t["ok"] for t in _turns(events))  # no turn of theirs failed and ended it
    bench.stop()
    _until(bench, _over)


class _Broken:
    """A backend whose every turn fails."""

    name = "broken"

    def run(self, spec: Any, messages: Any, tools: Any) -> agent_commons.Turn:
        del spec, messages, tools
        raise TurnFailed("the pod is down")


def test_a_seat_lost_stays_lost_after_a_switch(
    bench: ui.Bench, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write(
        tmp_path / "good.yaml",
        "name: good\nbackend: scripted\ninstructions: Talk.\n"
        "options: {lines: ['One.', 'Two.', 'Three.']}\n",
    )
    _write(tmp_path / "bad.yaml", "name: bad\nbackend: scripted\ninstructions: Talk.\n")
    moot_file = _write(
        tmp_path / "moot.yaml",
        "name: lossy\nopening: Go.\npace: 0.2\nstop: {turns: 40}\non_error: continue\n"
        "failures_in_a_row: 1\nparticipants:\n  - agent: good.yaml\n  - agent: bad.yaml\n",
    )
    load = agent_commons.load

    def loaded(path: Path) -> Any:
        agent = load(path)
        return (
            agent_commons.agent_from(agent.spec, using=_Broken()) if path.stem == "bad" else agent
        )

    monkeypatch.setattr(ui, "load_agent", loaded)
    bench.start(str(moot_file))
    _until(bench, lambda es: any(t.get("unseated") for t in _turns(es)))
    assert bench.switch("open") is None
    _until(bench, lambda es: "switched" in _kinds(es))
    events = _until(bench, lambda es: len(_turns(es)) >= 2 or _over(es), within=10)
    assert [p["name"] for p in _opened(events)[0]["participants"]] == ["good"]
    assert all(t["speaker"] == "good" for t in _turns(events))
    bench.stop()
    _until(bench, _over)


def test_a_switch_out_of_open_ends_a_usage_limit_wait(
    bench: ui.Bench, limited: tuple[Path, _Limited], monkeypatch: pytest.MonkeyPatch
) -> None:
    moot_file, backend = limited
    monkeypatch.setattr(ui, "RETRY_EVERY", 60)  # a long wait: the switch mustn't sit it out
    bench.wait_out_limits(on=True)
    bench.start(str(moot_file), order="open", turns=3)
    _until(bench, lambda es: bool(_limited(es)))
    assert bench.switch("round-robin") is None
    events = _until(bench, lambda es: len(_turns(es)) >= 1 and "switched" in _kinds(es))
    (earlier,) = [e for e in events if e["kind"] == "earlier"]
    (failed,) = earlier["turns"]
    assert not failed["ok"]
    assert "hit your 5-hour limit" in failed["error"]  # it failed as unticking the box fails it
    assert _turns(events)[0]["text"] == "Back again."  # and round-robin took the seat's turn again
    assert backend.tries >= 2
    bench.stop()
    _until(bench, _over)


def test_stop_after_a_switch_is_asked_stops(bench: ui.Bench, with_you: Path) -> None:
    bench.start(str(with_you), pace=30)
    _until(bench, lambda es: len(_turns(es)) == 1)
    bench.switch("open")
    bench.stop()  # before the switch is done: Stop wins
    events = _until(bench, _over)
    bench.join(5)
    assert events[-1]["kind"] == "stopped"
    assert "switched" not in _kinds(_events(bench))


def test_a_second_run_is_refused_while_one_is_going(bench: ui.Bench, with_you: Path) -> None:
    assert bench.start(str(with_you)) is None
    _until(bench, _asked)
    assert bench.start(str(with_you)) == "a moot is already running; stop it first"


def test_a_run_of_a_moot_that_cannot_run_is_refused(bench: ui.Bench, tmp_path: Path) -> None:
    moot = _write(
        tmp_path / "moot.yaml",
        "name: m\nopening: x\nparticipants: [{agent: missing.yaml}]\nstop: {turns: 1}\n",
    )
    assert bench.start(str(moot)) is None  # refused in the run, as the command's run is
    events = _until(bench, _over)
    assert events[-1]["kind"] == "refused"
    assert "missing.yaml" in events[-1]["error"]


def test_the_person_is_asked_with_the_time_left(bench: ui.Bench, with_you: Path) -> None:
    bench.start(str(with_you))
    events = _until(bench, _asked)
    asking = events[-1]
    assert asking["name"] == "guest"
    assert 29 < asking["left"] <= 30


def test_the_time_left_counts_down_when_read_again(bench: ui.Bench, with_you: Path) -> None:
    bench.start(str(with_you))
    first = _until(bench, _asked)[-1]["left"]
    time.sleep(0.05)
    again = _events(bench)[-1]["left"]
    assert again < first


def test_a_person_with_no_wait_has_no_clock(bench: ui.Bench, with_you: Path) -> None:
    _write(with_you.parent / "you.yaml", "name: guest\nbackend: human\ninstructions: x\n")
    bench.start(str(with_you))
    assert _until(bench, _asked)[-1]["left"] is None


def _queued(events: list[Event]) -> list[str]:
    """What the page shows as queued for the guest: the last the events say."""
    return next((e["texts"] for e in reversed(events) if e["kind"] == "queued"), [])


def test_what_is_sent_between_turns_is_one_message_at_the_next(
    bench: ui.Bench, with_you: Path
) -> None:
    bench.start(str(with_you), pace=0.2)
    _until(bench, lambda es: len(_turns(es)) == 1)
    for text in ("First.", "Second,\non two lines.  ", "Third."):
        assert bench.send("guest", text) is None
    assert _queued(_events(bench)) == ["First.", "Second,\non two lines.", "Third."]
    events = _until(bench, lambda es: len(_turns(es)) >= 3)
    assert _turns(events)[2]["speaker"] == "guest"
    assert _turns(events)[2]["text"] == "First.\n\nSecond,\non two lines.\n\nThird."
    assert not _asked(events)  # posted at once, with no clock
    assert _queued(events) == []


def test_a_message_sent_after_the_turns_own_waits_for_the_next(
    bench: ui.Bench, with_you: Path
) -> None:
    bench.start(str(with_you), pace=0.1)
    _until(bench, _asked)
    bench.send("guest", "Now.")
    bench.send("guest", "And later.")
    events = _until(bench, _over)
    assert [t["text"] for t in _turns(events) if t["speaker"] == "guest"] == ["Now.", "And later."]
    assert sum(1 for e in events if e["kind"] == "asking") == 1


def test_queued_messages_wait_out_a_stop(bench: ui.Bench, with_you: Path) -> None:
    bench.load(str(with_you))
    assert bench.send("guest", "Before it starts.") is None
    bench.start(str(with_you), pace=30)
    _until(bench, lambda es: len(_turns(es)) == 1)
    bench.stop()
    assert _queued(_until(bench, _over)) == ["Before it starts."]  # said again for the new run
    bench.send("guest", "While it's stopped.")
    bench.start(str(with_you), turns=3)
    events = _until(bench, _over)
    assert _turns(events)[-1]["text"] == "Before it starts.\n\nWhile it's stopped."


def test_someone_who_left_cannot_send_and_their_queue_is_kept(
    bench: ui.Bench, with_you: Path
) -> None:
    bench.start(str(with_you), pace=0.3)
    _until(bench, lambda es: len(_turns(es)) == 1)
    bench.send("guest", "Before I go.")
    bench.leave("guest")
    assert bench.send("guest", "Wait.") == "guest left the moot; send when it's run again"
    said = [e for e in _events(bench) if e["kind"] == "queued"][-1]
    assert said == {"kind": "queued", "name": "guest", "texts": ["Before I go."], "left": True}
    _until(bench, _over)
    assert bench.send("guest", "Back.") is None  # every seat is open again


def test_queued_messages_stay_with_their_moot(
    bench: ui.Bench, with_you: Path, tmp_path: Path
) -> None:
    other = _write(
        tmp_path / "other.yaml", with_you.read_text(encoding="utf-8").replace("with-you", "other")
    )
    bench.load(str(with_you))
    bench.send("guest", "For the first.")
    bench.load(str(other))
    assert _queued(_events(bench)) == []
    bench.load(str(with_you))
    assert _queued(_events(bench)) == ["For the first."]


def test_sending_is_refused_for_no_one_and_for_nothing(bench: ui.Bench, with_you: Path) -> None:
    assert bench.send("guest", "Too early.") == "no person here is named guest"
    bench.load(str(with_you))
    assert bench.send("builder", "Not a person.") == "no person here is named builder"
    assert bench.send("guest", "  ") == "nothing to send; passing waits for guest's turn"


def test_what_the_person_sends_is_their_turn(bench: ui.Bench, with_you: Path) -> None:
    bench.start(str(with_you))
    _until(bench, _asked)
    assert bench.send("guest", "What does it cost?\r\nRoughly.  \n") is None
    _until(bench, lambda es: sum(1 for e in es if e["kind"] == "asking") == 2)
    assert bench.send("guest", "") is None  # asked again at turn 6
    events = _until(bench, _over)
    guest = [t for t in _turns(events) if t["speaker"] == "guest"]
    assert guest[0]["text"] == "What does it cost?\nRoughly."
    assert guest[0]["model"] == "human"
    assert {"kind": "answered", "name": "guest", "how": "sent"} in events
    # the agents saw it: the transcript is the conversation
    assert "What does it cost?" in (with_you.parent / "with-you.jsonl").read_text(encoding="utf-8")


def test_sending_an_empty_box_passes(bench: ui.Bench, with_you: Path) -> None:
    bench.start(str(with_you))
    _until(bench, _asked)
    assert bench.send("guest", "  \n") is None
    events = _until(bench, lambda es: len(_turns(es)) >= 3)
    assert _turns(events)[2] == {**_turns(events)[2], "speaker": "guest", "text": "", "ok": True}
    assert {"kind": "answered", "name": "guest", "how": "passed"} in events


def test_a_turn_not_sent_in_time_passes(bench: ui.Bench, with_you: Path) -> None:
    _write(
        with_you.parent / "you.yaml",
        "name: guest\nbackend: human\ninstructions: x\noptions: {wait: 0.05}\n",
    )
    bench.start(str(with_you))
    events = _until(bench, lambda es: len(_turns(es)) >= 3)
    assert _turns(events)[2]["text"] == ""
    assert {"kind": "answered", "name": "guest", "how": "timed out"} in events


def test_a_person_who_leaves_fails_their_turns_from_then_on(
    bench: ui.Bench, with_you: Path
) -> None:
    bench.start(str(with_you))
    _until(bench, _asked)
    assert bench.leave("guest") is None
    events = _until(bench, _over)
    guest = [t for t in _turns(events) if t["speaker"] == "guest"]
    assert [t["ok"] for t in guest] == [False, False]
    assert guest[0]["error"] == "TurnFailed: guest: left the moot"
    assert {"kind": "answered", "name": "guest", "how": "left"} in events
    assert sum(1 for e in events if e["kind"] == "asking") == 1  # not asked again


def test_a_person_can_leave_before_their_turn(bench: ui.Bench, with_you: Path) -> None:
    bench.start(str(with_you), pace=0.2)
    _until(bench, _asked)
    bench.send("guest", "One thing first.")
    _until(bench, lambda es: len(_turns(es)) >= 3)
    assert bench.leave("guest") is None  # while the agents talk
    events = _until(bench, _over)
    assert sum(1 for e in events if e["kind"] == "asking") == 1
    assert [t["ok"] for t in _turns(events) if t["speaker"] == "guest"] == [True, False]


def test_leaving_between_runs_is_refused_and_costs_nothing(bench: ui.Bench, with_you: Path) -> None:
    assert bench.leave("guest") == "no moot is running"
    bench.start(str(with_you))
    assert _until(bench, _asked)[-1]["name"] == "guest"


def test_leaving_names_a_person(bench: ui.Bench) -> None:
    assert bench.leave("") == "leave as whom?"


def test_stopping_while_the_person_is_asked_keeps_their_turn_for_later(
    bench: ui.Bench, with_you: Path
) -> None:
    bench.start(str(with_you))
    _until(bench, _asked)
    assert bench.stop() is None
    events = _until(bench, _over)
    assert events[-1]["kind"] == "stopped"
    bench.join(5)
    assert [t["speaker"] for t in _turns(events)] == ["builder", "skeptic"]
    # going on gives the turn back to the person
    bench.start(str(with_you))
    events = _until(bench, _asked)
    assert events[-1]["name"] == "guest"


def test_stopping_between_turns_stops_after_the_turn_in_progress(
    bench: ui.Bench, hello_copy: Path
) -> None:
    bench.start(str(hello_copy), pace=30)
    _until(bench, lambda es: len(_turns(es)) >= 1)
    started = time.monotonic()
    bench.stop()
    events = _until(bench, _over)
    assert time.monotonic() - started < 5  # the pace's wait is cut short
    assert events[-1]["kind"] == "stopped"
    assert [t["turn"] for t in _turns(events)] == [1]


def test_stopping_says_how_long_ago_stop_was_asked(bench: ui.Bench, hello_copy: Path) -> None:
    bench.start(str(hello_copy), pace=30)
    _until(bench, lambda es: len(_turns(es)) >= 1)
    bench.stop()
    first = next(e for e in _events(bench) if e["kind"] == "stopping")
    assert first["open"] is False
    assert 0 <= first["since"] < 1
    time.sleep(0.05)
    again = next(e for e in _events(bench) if e["kind"] == "stopping")
    # a page that comes later counts from Stop, not from when it opened
    assert again["since"] > first["since"]
    assert "_since" not in again


class _Held:
    """A backend whose turn waits until the test lets it go."""

    name = "held"

    def __init__(self) -> None:
        self.started = threading.Event()
        self.go = threading.Event()

    def run(self, spec: Any, messages: Any, tools: Any) -> agent_commons.Turn:
        del spec, messages, tools
        self.started.set()
        self.go.wait(10)
        return agent_commons.Turn(text="Done.", model="held")


def test_a_second_stop_keeps_the_first_ones_clock(
    bench: ui.Bench, hello_copy: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    held = _Held()
    load = agent_commons.load
    monkeypatch.setattr(
        ui, "load_agent", lambda path: agent_commons.agent_from(load(path).spec, using=held)
    )
    bench.start(str(hello_copy))
    assert held.started.wait(5)
    bench.stop()
    first = next(e for e in _events(bench) if e["kind"] == "stopping")
    time.sleep(0.05)
    assert bench.stop() is None  # still running: the turn in progress isn't written yet
    held.go.set()
    events = _until(bench, _over)
    assert _kinds(events).count("stopping") == 1
    again = next(e for e in _events(bench) if e["kind"] == "stopping")
    assert again["since"] > first["since"]


def test_stopping_with_nothing_running(bench: ui.Bench) -> None:
    assert bench.stop() == "no moot is running"


def test_a_new_run_starts_the_events_afresh(bench: ui.Bench, hello_copy: Path) -> None:
    bench.start(str(hello_copy), turns=1)
    _until(bench, _over)
    bench.join(5)
    generation = bench.generation
    bench.start(str(hello_copy), turns=2)
    events = _until(bench, _over)
    assert bench.generation == generation + 1
    assert _kinds(events)[0] == "opened"
    assert [t["turn"] for t in _turns(events)] == [2]


def test_a_resumed_run_shows_the_turns_before_it(bench: ui.Bench, hello_copy: Path) -> None:
    bench.start(str(hello_copy), turns=2)
    _until(bench, _over)
    bench.join(5)
    bench.start(str(hello_copy), turns=3)
    events = _until(bench, _over)
    earlier = next(e for e in events if e["kind"] == "earlier")
    assert [t["turn"] for t in earlier["turns"]] == [1, 2]


def test_a_run_that_fails_says_why(
    bench: ui.Bench, hello_copy: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*_: object, **__: object) -> None:
        raise RuntimeError("the scheduler fell over")

    monkeypatch.setattr(ui, "run", broken)
    bench.start(str(hello_copy))
    events = _until(bench, _over)
    assert events[-1] == {"kind": "failed", "error": "RuntimeError: the scheduler fell over"}


@pytest.fixture
def hello_copy(hello: Path, tmp_path: Path) -> Path:
    """The hello example, copied: its transcript is written in the test's folder."""
    import shutil

    shutil.copytree(hello.parent, tmp_path / "hello")
    return tmp_path / "hello" / "moot.yaml"


# The page and its calls, served on this machine.


@pytest.fixture
def served(bench: ui.Bench) -> Iterator[tuple[ui.Server, str]]:
    server = ui.serve(bench, port=0)
    try:
        yield server, server.token
    finally:
        server.close()


def _call(
    server: ui.Server,
    method: str,
    path: str,
    body: object = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, str]:
    connection = http.client.HTTPConnection("127.0.0.1", server.port, timeout=5)
    try:
        data = json.dumps(body) if body is not None else None
        connection.request(method, path, body=data, headers=headers or {})
        response = connection.getresponse()
        return response.status, response.read().decode("utf-8")
    finally:
        connection.close()


@pytest.mark.enable_socket
def test_the_page_is_served_with_the_token(served: tuple[ui.Server, str]) -> None:
    server, token = served
    status, page = _call(server, "GET", f"/?token={token}")
    assert status == 200
    assert "<title>" in page
    assert server.url == f"http://127.0.0.1:{server.port}/?token={token}"


@pytest.mark.enable_socket
def test_the_page_has_its_own_icon(served: tuple[ui.Server, str]) -> None:
    server, token = served
    _, page = _call(server, "GET", f"/?token={token}")
    found = re.search(
        r'<link rel="icon" type="image/svg\+xml" href="data:image/svg\+xml,([^"]+)">', page
    )
    assert found is not None  # inline: the page asks the server for nothing else
    icon = unquote(found.group(1))
    assert icon.startswith("<svg ")
    assert icon.endswith("</svg>")


@pytest.mark.enable_socket
def test_a_call_without_the_token_is_refused(served: tuple[ui.Server, str]) -> None:
    server, token = served
    assert _call(server, "GET", "/")[0] == 403
    assert _call(server, "GET", "/?token=wrong")[0] == 403
    assert _call(server, "POST", "/stop", {})[0] == 403
    assert _call(server, "POST", "/stop", {}, {"X-Council-Token": "wrong"})[0] == 403
    assert _call(server, "POST", "/stop", {}, {"X-Council-Token": token})[0] == 409


@pytest.mark.enable_socket
def test_a_call_under_another_host_name_is_refused(served: tuple[ui.Server, str]) -> None:
    server, token = served
    # A page from elsewhere that has its name pointed at this machine.
    status, _ = _call(server, "GET", f"/?token={token}", headers={"Host": "evil.example"})
    assert status == 403


@pytest.mark.enable_socket
def test_a_moot_is_run_and_watched_through_the_calls(
    served: tuple[ui.Server, str], hello_copy: Path
) -> None:
    server, token = served
    sent = {"X-Council-Token": token, "Content-Type": "application/json"}
    status, body = _call(server, "POST", "/start", {"path": str(hello_copy)}, sent)
    assert (status, json.loads(body)) == (200, {"ok": True})
    connection = http.client.HTTPConnection("127.0.0.1", server.port, timeout=5)
    connection.request("GET", f"/events?token={token}")
    response = connection.getresponse()
    assert response.getheader("Content-Type") == "text/event-stream"
    seen: list[Event] = []
    while not _over(seen):
        line = response.readline().decode("utf-8")
        if line.startswith("data: "):
            event = json.loads(line[len("data: ") :])
            if event["kind"] != "reset":
                seen.append(event)
    connection.close()
    assert seen[-1]["kind"] == "ended"
    assert len(_turns(seen)) == 7


@pytest.mark.enable_socket
def test_a_refused_call_says_why(served: tuple[ui.Server, str]) -> None:
    server, token = served
    sent = {"X-Council-Token": token}
    status, body = _call(server, "POST", "/send", {"name": "guest", "text": "hi"}, sent)
    assert (status, json.loads(body)) == (409, {"error": "no person here is named guest"})
    status, body = _call(server, "POST", "/start", {"path": 3}, sent)
    assert status == 400
    assert _call(server, "POST", "/nowhere", {}, sent)[0] == 404
    assert _call(server, "GET", f"/nowhere?token={token}")[0] == 404
    connection = http.client.HTTPConnection("127.0.0.1", server.port, timeout=5)
    connection.request("POST", "/stop", body="not json", headers=sent)
    assert connection.getresponse().status == 400
    connection.close()


def test_the_command_serves_the_page(monkeypatch: pytest.MonkeyPatch, hello: Path) -> None:
    served: dict[str, Any] = {}

    def held(moot: str | None, port: int, browser: bool) -> int:
        served.update(moot=moot, port=port, browser=browser)
        return 0

    monkeypatch.setattr(ui, "main", held)
    assert main(["ui", str(hello), "--port", "8800", "--no-browser"]) == 0
    assert served == {"moot": str(hello), "port": 8800, "browser": False}


def test_loading_is_refused_while_a_moot_runs(bench: ui.Bench, with_you: Path) -> None:
    bench.start(str(with_you))
    _until(bench, _asked)
    assert bench.load(str(with_you)) == "a moot is running; stop it first"


@pytest.mark.enable_socket
def test_the_bench_is_served_until_ctrl_c(
    hello: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    opened: list[str] = []

    def interrupted(_: ui.Server) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(ui.Server, "wait", interrupted)
    monkeypatch.setattr("webbrowser.open", opened.append)
    assert ui.main(str(hello), 0, True) == 130
    err = capsys.readouterr().err
    assert err.startswith("The bench is at http://127.0.0.1:")
    assert err.endswith("stopped by Ctrl-C\n")
    assert opened == [err.split("The bench is at ")[1].split("\n")[0]]


@pytest.mark.enable_socket
def test_a_port_in_use_is_refused(
    served: tuple[ui.Server, str], capsys: pytest.CaptureFixture[str]
) -> None:
    server, _ = served
    assert ui.main(None, server.port, False) == 1
    assert f"can't serve on port {server.port}" in capsys.readouterr().err


# What the review of the bench found.


def test_a_start_during_a_load_keeps_the_runs_events(
    bench: ui.Bench, with_you: Path, hello_copy: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    checked = moot.check_seats

    def slow(seats: Any) -> None:
        monkeypatch.setattr(ui, "check_seats", checked)
        bench.start(str(with_you))
        _until(bench, _asked)
        checked(seats)

    monkeypatch.setattr(ui, "check_seats", slow)
    assert bench.load(str(hello_copy)) == "a moot is running; stop it first"
    assert _kinds(_events(bench))[0] == "opened"


def test_stopping_is_said_before_stopped(
    bench: ui.Bench, with_you: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    emit = bench._emit

    def late(event: Event) -> None:
        if event["kind"] == "stopping":
            time.sleep(0.2)  # the moot's thread gets there first
        emit(event)

    monkeypatch.setattr(bench, "_emit", late)
    bench.start(str(with_you))
    _until(bench, _asked)
    bench.stop()
    kinds = _kinds(_until(bench, _over))
    assert kinds[-2:] == ["stopping", "stopped"]


@pytest.mark.parametrize(
    ("turns", "pace", "refusal"),
    [
        (0, None, "turns is a whole number above zero"),
        (None, -1, "pace is a number of seconds, zero or more"),
        (None, float("nan"), "pace is a number of seconds, zero or more"),
        (None, 1e10, "pace is a number of seconds, zero or more"),
    ],
)
def test_turns_and_pace_out_of_range_are_refused(
    bench: ui.Bench, hello_copy: Path, turns: int | None, pace: float | None, refusal: str
) -> None:
    said = bench.start(str(hello_copy), turns=turns, pace=pace)
    assert said is not None
    assert said.startswith(refusal)
    assert not bench.running


@pytest.mark.enable_socket
def test_ctrl_c_waits_for_the_moot_to_stop(
    with_you: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    benches: list[ui.Bench] = []
    serve = ui.serve

    def served(bench: ui.Bench, port: int) -> ui.Server:
        benches.append(bench)
        return serve(bench, port)

    def interrupted(_: ui.Server) -> None:
        benches[0].start(str(with_you))
        _until(benches[0], _asked)
        raise KeyboardInterrupt

    monkeypatch.setattr(ui, "serve", served)
    monkeypatch.setattr(ui.Server, "wait", interrupted)
    assert ui.main(None, 0, False) == 130
    assert not benches[0].running
    assert _kinds(_events(benches[0]))[-1] == "stopped"
    assert "stopped by Ctrl-C" in capsys.readouterr().err


def test_a_run_joins_the_trace_its_environment_names(
    bench: ui.Bench, hello_copy: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TRACEPARENT", f"00-{'ab' * 16}-{'cd' * 8}-01")
    bench.start(str(hello_copy), turns=1)
    assert _turns(_until(bench, _over))[0]["trace_id"] == "ab" * 16


def test_a_start_loads_each_agent_once(
    bench: ui.Bench, hello_copy: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    loaded: list[str] = []
    load = agent_commons.load

    def counted(path: Path) -> Any:
        loaded.append(Path(path).name)
        return load(path)

    monkeypatch.setattr(ui, "load_agent", counted)
    bench.start(str(hello_copy), turns=1)
    events = _until(bench, _over)
    assert sorted(loaded) == ["greeter.yaml", "poet.yaml", "skeptic.yaml"]
    assert [p["name"] for p in events[0]["participants"]] == ["greeter", "skeptic", "bard"]


def test_loading_refuses_a_transcript_that_cannot_be_written(
    bench: ui.Bench, hello_copy: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ui, "_writable", lambda _: False, raising=False)
    refusal = bench.load(str(hello_copy))
    assert refusal is not None
    assert refusal.endswith("hello.jsonl can't be written")


# Usage limits, waited out when the page's box says to.

LIMIT = "You've hit your 5-hour limit · resets {at} (Asia/Bangkok) · out of usage credits"
BANGKOK = ZoneInfo("Asia/Bangkok")


def _at(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=BANGKOK)


def test_a_usage_limit_is_told_from_other_failures() -> None:
    assert ui.hit_limit(LIMIT.format(at="11:20pm"))
    assert ui.hit_limit("You've hit your weekly limit · resets Dec 25, 7am (Asia/Bangkok)")
    assert not ui.hit_limit("the pod timed out after 600 seconds")
    assert not ui.hit_limit("TurnFailed: guest: left the moot")


@pytest.mark.parametrize(
    ("said", "now", "reset"),
    [
        ("resets 11:20pm (Asia/Bangkok)", "2026-12-18T19:00", "2026-12-18T23:20"),
        ("resets 4:40am (Asia/Bangkok)", "2026-12-18T23:50", "2026-12-19T04:40"),
        ("resets 7am (Asia/Bangkok)", "2026-12-18T06:00", "2026-12-18T07:00"),
        ("resets 12pm (Asia/Bangkok)", "2026-12-18T06:00", "2026-12-18T12:00"),
        ("resets 12:30am (Asia/Bangkok)", "2026-12-18T14:00", "2026-12-19T00:30"),
        ("resets Dec 25, 7am (Asia/Bangkok)", "2026-12-18T06:00", "2026-12-25T07:00"),
        ("resets Dec 25 at 7am (Asia/Bangkok)", "2026-12-18T06:00", "2026-12-25T07:00"),
        ("resets Jan 2, 7am (Asia/Bangkok)", "2026-12-30T06:00", "2027-01-02T07:00"),
        ("resets Fri 7am (Asia/Bangkok)", "2026-12-21T06:00", "2026-12-25T07:00"),
        # Past, a limit that outlived its time: that time, not tomorrow's, until half a day on.
        ("resets 11:20pm (Asia/Bangkok)", "2026-12-18T23:21", "2026-12-18T23:20"),
        ("resets 4am (Asia/Bangkok)", "2026-12-18T09:00", "2026-12-18T04:00"),
        ("resets 9am (Asia/Bangkok)", "2026-12-18T23:00", "2026-12-19T09:00"),
    ],
)
def test_the_reset_time_is_read_from_the_limit(said: str, now: str, reset: str) -> None:
    assert ui.reset_of(f"You've hit your 5-hour limit · {said}", _at(now)) == _at(reset)


def test_a_reset_with_no_zone_is_this_machines_time() -> None:
    now = datetime(2026, 12, 18, 9, 0).astimezone()
    said = "You've hit your limit · resets 11:20pm"
    assert ui.reset_of(said, now) == now.replace(hour=23, minute=20)


@pytest.mark.parametrize(
    "said",
    [
        "You've hit your 5-hour limit · out of usage credits",
        "You've hit your 5-hour limit · resets soon",
        "You've hit your 5-hour limit · resets 13pm (Asia/Bangkok)",
        "You've hit your 5-hour limit · resets 11:75pm (Asia/Bangkok)",
        "You've hit your weekly limit · resets Feb 30, 7am (Asia/Bangkok)",
    ],
)
def test_a_limit_with_no_reset_time_that_can_be_read_gives_none(said: str) -> None:
    assert ui.reset_of(said, _at("2026-12-18T09:00")) is None


def test_an_unknown_zone_is_read_as_this_machines() -> None:
    now = datetime(2026, 12, 18, 9, 0).astimezone()
    said = "You've hit your limit · resets 11:20pm (Nowhere/Atlantis)"
    assert ui.reset_of(said, now) == now.replace(hour=23, minute=20)


class _Limited:
    """A backend that hits the usage limit `times` times, then speaks."""

    name = "limited"

    def __init__(self, times: int, said: str) -> None:
        self.times = times
        self.said = said
        self.tries = 0

    def run(self, spec: Any, messages: Any, tools: Any) -> agent_commons.Turn:
        del spec, messages, tools
        self.tries += 1
        if self.tries <= self.times:
            raise TurnFailed(f"the pod failed: {self.said}")
        return agent_commons.Turn(text="Back again.")


@pytest.fixture
def limited(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, _Limited]:
    """A moot of one agent whose backend is `_Limited`, hitting a limit with no reset time once."""
    _write(tmp_path / "pod.yaml", "name: pod\nbackend: scripted\ninstructions: Think.\n")
    moot_file = _write(
        tmp_path / "moot.yaml",
        "name: limited\nopening: What next?\npace: 0\nstop: {turns: 1}\non_error: continue\n"
        "participants:\n  - agent: pod.yaml\n",
    )
    backend = _Limited(1, "You've hit your 5-hour limit · out of usage credits")
    load = agent_commons.load

    def loaded(path: Path) -> Any:
        agent = load(path)
        return agent_commons.agent_from(agent.spec, using=backend)

    monkeypatch.setattr(ui, "load_agent", loaded)
    monkeypatch.setattr(ui, "RETRY_EVERY", 0.2)
    return moot_file, backend


def _limited(events: list[Event]) -> list[Event]:
    return [e for e in events if e["kind"] == "limited"]


def test_waiting_out_is_off_until_the_box_is_ticked(
    bench: ui.Bench, limited: tuple[Path, _Limited]
) -> None:
    moot_file, backend = limited
    assert not bench.waiting_out_limits
    bench.start(str(moot_file))
    events = _until(bench, _over)
    (turn,) = _turns(events)
    assert not turn["ok"]
    assert "hit your 5-hour limit" in turn["error"]
    assert backend.tries == 1
    assert _limited(events) == []


def test_a_limit_with_no_reset_time_is_tried_again_after_the_wait(
    bench: ui.Bench, limited: tuple[Path, _Limited]
) -> None:
    moot_file, backend = limited
    bench.wait_out_limits(on=True)
    bench.start(str(moot_file))
    events = _until(bench, _over)
    (turn,) = _turns(events)
    assert turn["ok"]
    assert turn["text"] == "Back again."
    assert backend.tries == 2
    (waited,) = _limited(events)
    assert waited["name"] == "pod"
    assert waited["reset"] is False
    assert "hit your 5-hour limit" in waited["error"]
    assert datetime.fromisoformat(waited["until"]).tzinfo is not None
    assert _kinds(events).count("speaking") == 2  # said again when the turn is tried again


def test_a_limit_hit_again_is_waited_out_again(
    bench: ui.Bench, limited: tuple[Path, _Limited]
) -> None:
    moot_file, backend = limited
    backend.times = 3
    bench.wait_out_limits(on=True)
    bench.start(str(moot_file))
    events = _until(bench, _over)
    assert _turns(events)[0]["ok"]
    assert backend.tries == 4
    assert len(_limited(events)) == 3


def test_a_limit_is_tried_again_after_its_reset_time(
    bench: ui.Bench, limited: tuple[Path, _Limited], monkeypatch: pytest.MonkeyPatch
) -> None:
    moot_file, backend = limited
    real = datetime.now(BANGKOK)
    reset = real.replace(second=0, microsecond=0) + timedelta(minutes=2)
    ahead = reset - real - timedelta(seconds=0.3)  # the bench's clock, 0.3 seconds before the reset
    monkeypatch.setattr(ui, "_now", lambda: datetime.now(BANGKOK) + ahead)
    backend.said = LIMIT.format(at=reset.strftime("%I:%M%p").lstrip("0").lower())
    monkeypatch.setattr(ui, "RETRY_EVERY", 60)  # were the reset not read, the test would time out
    monkeypatch.setattr(ui, "RESET_MARGIN", 0)
    bench.wait_out_limits(on=True)
    bench.start(str(moot_file))
    events = _until(bench, _over)
    assert _turns(events)[0]["ok"]
    (waited,) = _limited(events)
    assert waited["reset"] is True
    assert datetime.fromisoformat(waited["until"]) == reset


def test_a_reset_time_already_past_is_tried_again_in_an_hour(
    bench: ui.Bench, limited: tuple[Path, _Limited]
) -> None:
    moot_file, backend = limited
    past = datetime.now(BANGKOK) - timedelta(minutes=5)
    backend.said = LIMIT.format(at=past.strftime("%I:%M%p").lstrip("0").lower())
    bench.wait_out_limits(on=True)
    bench.start(str(moot_file))
    started = datetime.now(UTC)
    events = _until(bench, _over)
    assert _turns(events)[0]["ok"]
    (waited,) = _limited(events)
    assert waited["reset"] is False  # the limit outlived its time: as if it gave none
    shown = datetime.fromisoformat(waited["until"])  # to the second
    assert shown >= started - timedelta(seconds=1)
    assert backend.tries == 2


def test_each_wait_is_an_event_on_the_turns_span(
    bench: ui.Bench, limited: tuple[Path, _Limited], monkeypatch: pytest.MonkeyPatch
) -> None:
    moot_file, _ = limited
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    monkeypatch.setattr(ui, "exporting", lambda: contextlib.nullcontext(provider.get_tracer("t")))
    bench.wait_out_limits(on=True)
    bench.start(str(moot_file))
    events = _until(bench, _over)
    bench.join(5)
    (turn,) = [s for s in exporter.get_finished_spans() if s.name == "turn 1"]
    (waited,) = turn.events
    assert waited.name == "council_of_the_wise.usage_limit"
    assert waited.attributes is not None
    assert waited.attributes["council_of_the_wise.retry_at"] == _limited(events)[0]["until"]
    assert "hit your 5-hour limit" in str(waited.attributes["exception.message"])


def test_other_failures_are_not_waited_out(bench: ui.Bench, limited: tuple[Path, _Limited]) -> None:
    moot_file, backend = limited
    backend.said = "the pod timed out after 600 seconds"
    bench.wait_out_limits(on=True)
    bench.start(str(moot_file))
    events = _until(bench, _over)
    assert not _turns(events)[0]["ok"]
    assert backend.tries == 1
    assert _limited(events) == []


def test_stopping_during_the_wait_keeps_the_turn_for_later(
    bench: ui.Bench, limited: tuple[Path, _Limited], monkeypatch: pytest.MonkeyPatch
) -> None:
    moot_file, backend = limited
    monkeypatch.setattr(ui, "RETRY_EVERY", 60)
    bench.wait_out_limits(on=True)
    bench.start(str(moot_file))
    _until(bench, lambda events: bool(_limited(events)))
    bench.stop()
    events = _until(bench, _over)
    assert events[-1]["kind"] == "stopped"
    assert _turns(events) == []
    assert backend.tries == 1
    assert (
        not (moot_file.parent / "limited.jsonl").exists()
        or not (moot_file.parent / "limited.jsonl").read_text(encoding="utf-8").strip()
    )


def test_unticking_the_box_during_the_wait_fails_the_turn(
    bench: ui.Bench, limited: tuple[Path, _Limited], monkeypatch: pytest.MonkeyPatch
) -> None:
    moot_file, backend = limited
    monkeypatch.setattr(ui, "RETRY_EVERY", 60)
    bench.wait_out_limits(on=True)
    bench.start(str(moot_file))
    _until(bench, lambda events: bool(_limited(events)))
    bench.wait_out_limits(on=False)
    events = _until(bench, _over)
    (turn,) = _turns(events)
    assert not turn["ok"]
    assert "hit your 5-hour limit" in turn["error"]
    assert backend.tries == 1


@pytest.mark.enable_socket
def test_the_box_is_set_through_a_call(served: tuple[ui.Server, str], bench: ui.Bench) -> None:
    server, token = served
    headers = {"X-Council-Token": token, "Host": f"127.0.0.1:{server.port}"}
    ticked = []
    for wait in (True, False):
        assert _call(server, "POST", "/limits", {"wait": wait}, headers)[0] == 200
        ticked.append(bench.waiting_out_limits)
        assert _call(server, "GET", f"/limits?token={token}")[1] == json.dumps({"wait": wait})
    assert ticked == [True, False]
    assert [e for e in _events(bench) if e["kind"] == "limits"] == [
        {"kind": "limits", "wait": True},
        {"kind": "limits", "wait": False},
    ]
    status, body = _call(server, "POST", "/limits", {"wait": "yes"}, headers)
    assert status == 400
    assert "'wait'" in body
    assert _call(server, "POST", "/limits", {"wait": True}, {"Host": headers["Host"]})[0] == 403


# An open moot at the bench


@pytest.fixture
def open_with_you(tmp_path: Path) -> Path:
    """An open moot of two scripted agents, who say their piece and keep quiet, and a person."""
    for name, said in (("builder", "Ship it."), ("skeptic", "Prove it.")):
        _write(
            tmp_path / f"{name}.yaml",
            f"name: {name}\nbackend: scripted\ninstructions: Talk.\n"
            f"options: {{lines: ['{said}', {', '.join(['PASS'] * 20)}]}}\n",
        )
    _write(tmp_path / "you.yaml", "name: guest\nbackend: human\ninstructions: Push them.\n")
    return _write(
        tmp_path / "moot.yaml",
        "name: open-with-you\nopening: What next?\norder: open\nstop: {turns: 20}\n"
        "president: builder\nscribe: skeptic\n"
        "participants:\n  - agent: builder.yaml\n  - agent: skeptic.yaml\n  - agent: you.yaml\n",
    )


def test_loading_an_open_moot_shows_its_order_and_roles(
    bench: ui.Bench, open_with_you: Path
) -> None:
    assert bench.load(str(open_with_you)) is None
    loaded = _events(bench)[0]
    assert (loaded["order"], loaded["president"], loaded["scribe"]) == (
        "open",
        "builder",
        "skeptic",
    )
    assert (open_with_you.parent / "shared").exists() is False  # nothing made by a load


def test_in_an_open_moot_what_a_person_sends_goes_in_at_once(
    bench: ui.Bench, open_with_you: Path
) -> None:
    bench.start(str(open_with_you))
    _until(bench, lambda es: len(_turns(es)) >= 1)
    assert bench.send("guest", "Cost?  ") is None
    events = _until(bench, lambda es: any(t["speaker"] == "guest" for t in _turns(es)))
    guest = next(t for t in _turns(events) if t["speaker"] == "guest")
    assert guest["text"] == "Cost?"
    assert guest["model"] == "human"
    assert not _asked(events)
    assert "speaking" not in _kinds(events)  # the seats say what they're doing instead
    assert {"kind": "doing", "name": "builder", "what": "writing"} in events
    assert bench.send("guest", "   ") == "nothing to send"
    bench.stop()
    events = _until(bench, _over)
    stopping = next(e for e in events if e["kind"] == "stopping")
    assert stopping["open"] is True
    assert stopping["since"] >= 0
    assert events[-1]["kind"] == "stopped"


def test_what_a_person_sent_before_an_open_moot_starts_goes_in_when_it_does(
    bench: ui.Bench, open_with_you: Path
) -> None:
    bench.load(str(open_with_you))
    bench.send("guest", "First.")
    bench.send("guest", "Second.")
    bench.start(str(open_with_you))
    events = _until(bench, lambda es: any(t["speaker"] == "guest" for t in _turns(es)))
    assert [t["text"] for t in _turns(events) if t["speaker"] == "guest"] == ["First.\n\nSecond."]
    assert _queued(events) == []


def test_what_a_person_sends_as_an_open_moot_stops_is_kept_for_the_next_run(
    bench: ui.Bench, open_with_you: Path
) -> None:
    bench.start(str(open_with_you))
    _until(bench, lambda es: len(_turns(es)) >= 1)
    bench.stop()
    assert bench.send("guest", "Too late.") is None
    events = _until(bench, _over)
    assert all(t["speaker"] != "guest" for t in _turns(events))
    assert _queued(events) == ["Too late."]


def test_leaving_an_open_moot_lets_it_end_quiet(bench: ui.Bench, open_with_you: Path) -> None:
    bench.start(str(open_with_you))
    _until(bench, lambda es: len(_turns(es)) >= 1)
    assert bench.leave("guest") is None
    events = _until(bench, _over)
    assert events[-1]["kind"] == "ended"
    assert "stopped by quiet" in events[-1]["summary"]
