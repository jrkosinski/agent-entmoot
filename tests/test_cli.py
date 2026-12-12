"""The command line."""

from __future__ import annotations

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
