"""The command line."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from agent_entmoot.cli import main


def test_check_names_the_participants(hello: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["check", str(hello)]) == 0
    out = capsys.readouterr().out
    assert out == "hello: greeter, skeptic, bard; round-robin, pace 0s, at most 9 turns\n"


def test_check_reports_a_moot_that_cannot_run(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    moot = tmp_path / "moot.yaml"
    moot.write_text(
        "name: m\nopening: x\nparticipants: [{agent: missing.yaml}]\nstop: {turns: 1}\n",
        encoding="utf-8",
    )
    assert main(["check", str(moot)]) == 1
    assert "missing.yaml" in capsys.readouterr().err


def test_check_refuses_a_granted_server_that_clashes_with_the_agents_own(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "builder.yaml").write_text(
        "name: builder\nbackend: claude\ninstructions: Build.\n"
        "capabilities: [{MCP: {id: w, url: 'https://own.invalid/mcp'}}]\n",
        encoding="utf-8",
    )
    moot = tmp_path / "moot.yaml"
    moot.write_text(
        "name: m\nopening: x\nstop: {turns: 1}\nparticipants:\n"
        "  - agent: builder.yaml\n"
        "    tools: [{MCP: {id: w, url: 'https://granted.invalid/mcp'}}]\n",
        encoding="utf-8",
    )
    assert main(["check", str(moot)]) == 1  # the spec is checked before Claude Code is looked for
    assert "builder: two MCP servers named 'w'" in capsys.readouterr().err


def test_run_prints_turns_and_writes_the_transcript(
    hello: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "t.jsonl"
    assert main(["run", str(hello), "--transcript", str(out), "--pace", "0"]) == 0
    captured = capsys.readouterr()
    assert captured.out.startswith("[1] greeter: Hello, everyone.\n[2] skeptic: Hello is a claim.")
    assert "7 turns, 0 failed, stopped by phrase" in captured.err
    assert out.read_text(encoding="utf-8").count("\n") == 7


def test_run_quiet_and_default_transcript_path(
    hello: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    assert main(["run", str(hello), "--quiet", "--turns", "2"]) == 0
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "2 turns" in captured.err
    assert (tmp_path / "hello.jsonl").exists()


def test_run_reports_a_bad_moot(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["run", str(tmp_path / "none.yaml")]) == 1
    assert "can't read" in capsys.readouterr().err


def test_render_to_stdout_and_to_a_file(
    hello: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "t.jsonl"
    main(["run", str(hello), "--transcript", str(out), "--quiet"])
    capsys.readouterr()
    assert main(["render", str(out)]) == 0
    text = capsys.readouterr().out
    assert text.startswith("# hello\n")
    assert "## 7. greeter" in text
    md = tmp_path / "t.md"
    assert main(["render", str(out), "-o", str(md)]) == 0
    assert md.read_text(encoding="utf-8") == text


def test_check_asks_each_backend_whether_it_can_run(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "archivist.yaml").write_text(
        "name: archivist\nbackend: pod\ninstructions: x\noptions: {pod: no-such-pod}\n",
        encoding="utf-8",
    )
    moot = tmp_path / "moot.yaml"
    moot.write_text(
        "name: m\nopening: x\nparticipants: [{agent: archivist.yaml}]\nstop: {turns: 1}\n",
        encoding="utf-8",
    )
    assert main(["check", str(moot)]) == 1
    assert "archivist:" in capsys.readouterr().err
    assert main(["run", str(moot), "--transcript", str(tmp_path / "t.jsonl")]) == 1
    assert "archivist:" in capsys.readouterr().err
    assert not (tmp_path / "t.jsonl").exists()  # refused before the first turn


def test_check_says_when_a_backend_is_unavailable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("AGENT_COMMONS_CLAUDE", str(tmp_path / "no-claude"))
    (tmp_path / "builder.yaml").write_text(
        "name: builder\nbackend: claude\ninstructions: x\n", encoding="utf-8"
    )
    moot = tmp_path / "moot.yaml"
    moot.write_text(
        "name: m\nopening: x\nparticipants: [{agent: builder.yaml}]\nstop: {turns: 1}\n",
        encoding="utf-8",
    )
    assert main(["check", str(moot)]) == 1
    assert "builder:" in capsys.readouterr().err


def test_a_failed_turn_is_printed_with_its_error(capsys: pytest.CaptureFixture[str]) -> None:
    from agent_entmoot import Record
    from agent_entmoot.cli import _say

    _say(Record(moot="m", turn=3, at="t", speaker="archivist", text="", ok=False, error="E: x"))
    assert capsys.readouterr().out == "[3] archivist failed: E: x\n"
    _say(
        Record(
            moot="m",
            turn=4,
            at="t",
            speaker="archivist",
            text="",
            ok=False,
            error="E",
            unseated=True,
        )
    )
    assert capsys.readouterr().out == "[4] archivist failed, and loses its seat: E\n"


def test_the_closing_line_names_who_lost_their_seats() -> None:
    from agent_entmoot.cli import _summary
    from agent_entmoot.moot import Outcome

    outcome = Outcome(turns=9, failed=4, stopped_by="turns", trace_id="t", unseated=("a", "b"))
    assert _summary(outcome, Path("t.jsonl")) == (
        "9 turns, 4 failed, a and b lost their seats, stopped by turns; transcript t.jsonl"
    )
    one = replace(outcome, unseated=("a",))
    assert "4 failed, a lost its seat, stopped" in _summary(one, Path("t.jsonl"))
    assert "4 failed, stopped" in _summary(replace(outcome, unseated=()), Path("t.jsonl"))


def test_render_of_a_transcript_that_is_not_there(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["render", str(tmp_path / "none.jsonl")]) == 1
    assert "none.jsonl: no such transcript" in capsys.readouterr().err
