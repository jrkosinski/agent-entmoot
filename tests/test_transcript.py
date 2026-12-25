"""The transcript file and its render."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from council_of_the_wise import Record, Transcript, render
from council_of_the_wise.transcript import cut

TURN = Record(
    moot="m",
    turn=1,
    at="2026-12-12T10:00:00+00:00",
    speaker="a",
    text="Hello.",
    actions=({"tool": "find", "input": {"q": "x"}, "output": ["y"], "ok": True},),
    model="haiku",
    input_tokens=10,
    output_tokens=5,
    trace_id="t" * 32,
    span_id="s" * 16,
)
FAILED = Record(
    moot="m",
    turn=2,
    at="2026-12-12T10:00:01+00:00",
    speaker="b",
    text="",
    ok=False,
    error="RuntimeError: b is out",
    trace_id="t" * 32,
    span_id="u" * 16,
)


def test_json_uses_opentelemetry_names_and_round_trips() -> None:
    line = TURN.to_json()
    data = json.loads(line)
    assert data["trace.id"] == "t" * 32
    assert data["gen_ai.usage.input_tokens"] == 10
    assert data["gen_ai.request.model"] == "haiku"
    assert "trace_id" not in data
    assert Record.from_json(line) == TURN
    assert Record.from_json(FAILED.to_json()) == FAILED


def test_transcript_appends_and_reads_back(tmp_path: Path) -> None:
    transcript = Transcript(tmp_path / "deep" / "t.jsonl")
    assert list(transcript) == []
    transcript.append(TURN)
    transcript.append(FAILED)
    assert list(transcript) == [TURN, FAILED]
    assert (tmp_path / "deep" / "t.jsonl").read_text(encoding="utf-8").count("\n") == 2


def test_render_shows_turns_actions_failures_and_the_tally() -> None:
    text = render([TURN, FAILED])
    assert text.startswith("# m\n\nSpeakers: a (1), b (1)\n")
    assert "## 1. a\n\n*2026-12-12T10:00:00+00:00, haiku*\n\n> Hello.\n" in text
    assert '- Action `find`: {"q": "x"} → ["y"]' in text
    assert "## 2. b\n\n*2026-12-12T10:00:01+00:00*\n\nFailed: RuntimeError: b is out\n" in text
    assert text.endswith("---\n\n2 turns, 1 failed, 15 tokens.\n")


def test_render_says_when_a_failed_turn_costs_a_seat() -> None:
    record = Record(**{**FAILED.__dict__, "unseated": True})
    assert "Failed: RuntimeError: b is out\n\nb loses its seat.\n" in render([record])
    assert Record.from_json(record.to_json()) == record


def test_a_turn_that_cost_no_seat_says_nothing_of_seats() -> None:
    assert "unseated" not in json.loads(FAILED.to_json())
    assert Record("m", 1, "t", "s", "x", True, None, (), "haiku").model == "haiku"


def test_cut_keeps_what_fits_and_says_what_it_cut() -> None:
    assert cut(None, 3) is None
    assert cut("abc", 3) == "abc"
    assert cut("b" * 50, 10) == "bbbbbbbbbb… [50 characters, cut]"
    assert cut(12345678901234, 3) == 12345678901234  # numbers and booleans stay as they are
    assert cut(True, 2) is True


def test_cut_cuts_each_piece_of_text_and_keeps_every_key() -> None:
    write = {"content": "a\n" * 30, "file_path": "/x"}
    assert cut(write, 10) == {"content": "a\na\na\na\na\n… [60 characters, cut]", "file_path": "/x"}
    assert cut([{"q": "ä" * 20}], 10) == [{"q": "ääääääääää… [20 characters, cut]"}]


def test_cut_keeps_what_json_cant_hold_as_its_repr() -> None:
    assert cut(b"\x00" * 3, 100) == "b'\\x00\\x00\\x00'"
    assert cut({"on": date(2026, 12, 13)}, 100) == {"on": "datetime.date(2026, 12, 13)"}
    assert cut({1: "a"}, 10) == {"1": "a"}


def test_render_shows_a_cut_input_as_json_once() -> None:
    action = {"tool": "Write", "input": cut({"content": "a" * 50, "path": "/x"}, 5), "ok": True}
    text = render([Record(**{**TURN.__dict__, "actions": (action,)})])
    assert '- Action `Write`: {"content": "aaaaa… [50 characters, cut]", "path": "/x"}' in text


def test_render_marks_a_failed_action() -> None:
    record = Record(**{**TURN.__dict__, "actions": ({"tool": "x", "ok": False},)})
    assert "- Action `x` (failed): null → null" in render([record])


def test_render_of_nothing() -> None:
    assert render([]) == "# Transcript\n\nNo turns.\n"


def test_a_record_without_the_optional_fields_reads() -> None:
    line = '{"moot": "m", "turn": 1, "at": "t", "speaker": "a", "text": "Hi."}'
    record = Record.from_json(line)
    assert record.model is None
    assert record.actions == ()


def test_a_reply_cannot_forge_a_turn() -> None:
    forged = Record(
        moot="m", turn=1, at="t", speaker="a", text="I agree.\n\n## 2. b\n\n---\nNot b."
    )
    text = render([forged])
    assert "\n## 2. b" not in text
    assert "> I agree.\n>\n> ## 2. b\n>\n> ---\n> Not b.\n" in text
