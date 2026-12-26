"""The command line."""

from __future__ import annotations

import io
import os
import shutil
import threading
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import pytest
from agent_commons.registry import backends

from conftest import EXAMPLES
from council_of_the_wise.cli import main


def test_check_names_the_participants(hello_here: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["check", str(hello_here)]) == 0
    out = capsys.readouterr().out
    assert out == "hello: greeter, skeptic, bard; round-robin, pace 0s, at most 9 turns\n"


def test_check_names_the_judge_and_how_often_it_reads(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    for name in ("ann", "jude"):
        (tmp_path / f"{name}.yaml").write_text(
            f"name: {name}\nbackend: scripted\ninstructions: x\noptions: {{lines: [x]}}\n",
            encoding="utf-8",
        )
    moot = tmp_path / "moot.yaml"
    moot.write_text(
        "name: m\nopening: x\nparticipants: [{agent: ann.yaml}]\nstop: {turns: 6}\n"
        "judge: {agent: jude.yaml, every: 3}\n",
        encoding="utf-8",
    )
    assert main(["check", str(moot)]) == 0
    out = capsys.readouterr().out
    assert out == "m: ann; round-robin, pace 0s, at most 6 turns, read by judge every 3 turns\n"


def test_check_says_the_first_round_is_blind(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "ann.yaml").write_text(
        "name: ann\nbackend: scripted\ninstructions: x\noptions: {lines: [x]}\n", encoding="utf-8"
    )
    moot = tmp_path / "moot.yaml"
    moot.write_text(
        "name: m\nopening: x\nparticipants: [{agent: ann.yaml}]\nstop: {turns: 6}\n"
        "blind_first_round: true\n",
        encoding="utf-8",
    )
    assert main(["check", str(moot)]) == 0
    out = capsys.readouterr().out
    assert out == "m: ann; round-robin, pace 0s, at most 6 turns, the first round blind\n"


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
    assert captured.out.startswith(
        "[0] host: Say hello, in your own way, and keep it to a sentence.\n"
        "[1] greeter: Hello, everyone.\n[2] skeptic: Hello is a claim."
    )
    assert "7 turns, 0 failed, stopped by phrase" in captured.err
    assert out.read_text(encoding="utf-8").count("\n") == 7


@pytest.fixture
def hello_here(tmp_path: Path) -> Path:
    """A copy of the hello example, so its transcript is written beside the copy."""
    shutil.copytree(
        EXAMPLES / "hello", tmp_path / "hello", ignore=shutil.ignore_patterns("*.jsonl")
    )
    return tmp_path / "hello" / "moot.yaml"


def test_run_quiet_and_the_transcript_beside_the_moot_file(
    hello_here: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    assert main(["run", str(hello_here), "--quiet", "--turns", "2"]) == 0
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "2 turns" in captured.err
    assert f"transcript {hello_here.parent / 'hello.jsonl'}" in captured.err
    assert (hello_here.parent / "hello.jsonl").exists()
    assert list(elsewhere.iterdir()) == []


def _numbers(out: str) -> list[str]:
    return [line.split("]")[0] + "]" for line in out.splitlines() if line.startswith("[")]


def test_a_second_run_goes_on_and_shows_the_last_round_first(
    hello_here: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["run", str(hello_here), "--turns", "4"]) == 0
    capsys.readouterr()
    assert main(["run", str(hello_here)]) == 0
    captured = capsys.readouterr()
    assert captured.out.startswith("[0] host: Say hello, in your own way")
    assert _numbers(captured.out) == ["[0]", "[2]", "[3]", "[4]", "[5]", "[6]", "[7]"]
    transcript = hello_here.parent / "hello.jsonl"
    assert f"resumed after turn 4; turn 1 is in {transcript}\n" in captured.err
    assert (
        f"7 turns, 0 failed, stopped by phrase, resumed after turn 4; transcript {transcript}"
        in (captured.err)
    )


def test_a_resume_with_every_turn_shown_says_only_where_it_resumed(
    hello_here: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["run", str(hello_here), "--turns", "2", "--quiet"]) == 0
    assert main(["run", str(hello_here), "--turns", "3"]) == 0
    captured = capsys.readouterr()
    assert _numbers(captured.out) == ["[0]", "[1]", "[2]", "[3]"]
    assert "resumed after turn 2\n" in captured.err


def test_a_finished_moot_says_nothing_was_left_to_take(
    hello_here: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["run", str(hello_here), "--quiet"]) == 0
    capsys.readouterr()
    assert main(["run", str(hello_here)]) == 0
    captured = capsys.readouterr()
    assert _numbers(captured.out) == ["[0]", "[5]", "[6]", "[7]"]
    assert captured.err.endswith("Nothing was left to take: move the transcript to start over.\n")
    assert main(["run", str(hello_here.parent / "moot.yaml"), "--turns", "7", "--quiet"]) == 0
    assert "move the transcript to start over" in capsys.readouterr().err


def test_a_moot_stopped_at_its_turn_limit_can_be_given_more(
    hello_here: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["run", str(hello_here), "--turns", "2", "--quiet"]) == 0
    assert main(["run", str(hello_here), "--turns", "2", "--quiet"]) == 0
    assert capsys.readouterr().err.endswith(
        "Nothing was left to take: raise the turn limit, or move the transcript to start over.\n"
    )


def test_check_says_a_run_would_go_on_from_the_transcript(
    hello_here: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["check", str(hello_here)]) == 0
    assert "transcript" not in capsys.readouterr().out
    assert main(["run", str(hello_here), "--turns", "3", "--quiet"]) == 0
    assert main(["check", str(hello_here)]) == 0
    out = capsys.readouterr().out
    transcript = hello_here.parent / "hello.jsonl"
    assert out.endswith(f"; {transcript} has 3 turns, and a run goes on from there\n")


def test_check_says_when_the_transcript_has_ended_the_moot(
    hello_here: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["run", str(hello_here), "--quiet"]) == 0
    capsys.readouterr()
    assert main(["check", str(hello_here)]) == 0
    transcript = hello_here.parent / "hello.jsonl"
    assert capsys.readouterr().out.endswith(
        f"; {transcript} has 7 turns and ended at its phrase: move it to start over\n"
    )
    hello_here.write_text(
        hello_here.read_text(encoding="utf-8").replace("turns: 9", "turns: 7"), encoding="utf-8"
    )
    transcript.write_text(
        "".join(transcript.read_text(encoding="utf-8").splitlines(keepends=True)[:7]).replace(
            "Goodbye", "Bye"
        ),
        encoding="utf-8",
    )
    assert main(["check", str(hello_here)]) == 0
    assert capsys.readouterr().out.endswith(
        f"; {transcript} has 7 turns, its turn limit: raise the limit, or move it to start over\n"
    )


def test_check_takes_the_transcript_a_run_would(
    hello_here: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    elsewhere = tmp_path / "runs" / "h.jsonl"
    assert (
        main(["run", str(hello_here), "--turns", "2", "--quiet", "--transcript", str(elsewhere)])
        == 0
    )
    capsys.readouterr()
    assert main(["check", str(hello_here), "--transcript", str(elsewhere)]) == 0
    assert capsys.readouterr().out.endswith(
        f"; {elsewhere} has 2 turns, and a run goes on from there\n"
    )


@pytest.mark.skipif(os.name != "posix" or os.geteuid() == 0, reason="needs POSIX permissions")
def test_check_refuses_a_transcript_that_cant_be_written(
    hello_here: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    hello_here.parent.chmod(0o500)
    try:
        assert main(["check", str(hello_here)]) == 1
    finally:
        hello_here.parent.chmod(0o700)
    assert "hello.jsonl can't be written" in capsys.readouterr().err


def test_turns_says_it_counts_the_whole_conversation(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        main(["run", "--help"])
    assert "the transcript's turns included" in " ".join(capsys.readouterr().out.split())


def test_every_example_line_fits_the_width() -> None:
    for path in sorted(EXAMPLES.glob("*/**/*.yaml")):
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            assert len(line) <= 100, f"{path.relative_to(EXAMPLES)}:{number}"


def test_another_moots_transcript_is_refused_by_the_command(
    hello_here: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    other = tmp_path / "other.jsonl"
    assert (
        main(["run", str(hello_here), "--turns", "1", "--quiet", "--transcript", str(other)]) == 0
    )
    renamed = hello_here.parent / "renamed.yaml"
    renamed.write_text(
        hello_here.read_text(encoding="utf-8").replace("name: hello", "name: renamed"),
        encoding="utf-8",
    )
    assert main(["run", str(renamed), "--quiet", "--transcript", str(other)]) == 1
    assert "is the transcript of moot 'hello', not 'renamed'" in capsys.readouterr().err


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
    from council_of_the_wise import Record
    from council_of_the_wise.cli import _say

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
    from council_of_the_wise.cli import _summary
    from council_of_the_wise.moot import Outcome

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


class Terminal(io.StringIO):
    """A terminal: what the person types, or what they read."""

    def isatty(self) -> bool:
        """Say it's a terminal, once it's open, as a closed file can't say."""
        super().isatty()
        return True


@pytest.fixture
def with_a_person(tmp_path: Path) -> Iterator[Path]:
    """A scripted builder and a person, four turns; the backends fresh, so no one has gone."""
    (tmp_path / "builder.yaml").write_text(
        'name: builder\nbackend: scripted\ninstructions: x\noptions: {lines: ["Ship it."]}\n',
        encoding="utf-8",
    )
    (tmp_path / "guest.yaml").write_text(
        "name: guest\nbackend: human\ninstructions: Push them on cost.\n", encoding="utf-8"
    )
    moot = tmp_path / "moot.yaml"
    moot.write_text(
        "name: m\nopening: What next?\nparticipants:\n  - agent: builder.yaml\n"
        "  - agent: guest.yaml\nstop:\n  turns: 4\n",
        encoding="utf-8",
    )
    backends.cache_clear()
    yield moot
    backends.cache_clear()


def _seated(monkeypatch: pytest.MonkeyPatch, typed: str) -> Terminal:
    """A person at the terminal who'll type this; what they're shown comes back."""
    monkeypatch.setattr("sys.stdin", Terminal(typed))
    screen = Terminal()
    monkeypatch.setattr("sys.stderr", screen)
    return screen


def test_a_person_reads_each_turn_once(
    with_a_person: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    screen = _seated(monkeypatch, "Cost?\n\nFine.\n\n")
    printed = Terminal()
    monkeypatch.setattr("sys.stdout", printed)
    assert main(["run", str(with_a_person), "--transcript", str(tmp_path / "t.jsonl")]) == 0
    assert printed.getvalue() == (
        "[0] host: What next?\n"
        "[1] builder: Ship it.\n"
        "[2] guest: Cost?\n"
        "[3] builder: Ship it.\n"
        "[4] guest: Fine.\n"
    )
    shown = screen.getvalue()
    assert shown.count("guest, your brief: Push them on cost.") == 1
    assert shown.count("guest, your turn.") == 2
    assert "Ship it." not in shown
    assert "What next?" not in shown


def test_quiet_leaves_the_person_shown_the_conversation(
    with_a_person: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    screen = _seated(monkeypatch, "Cost?\n\nFine.\n\n")
    out = str(tmp_path / "t.jsonl")
    assert main(["run", str(with_a_person), "--transcript", out, "--quiet"]) == 0
    assert capsys.readouterr().out == ""
    shown = screen.getvalue()
    assert "host: What next?\nbuilder: Ship it.\n" in shown
    assert "builder: Ship it.\nguest, your turn." in shown


def test_a_pass_is_printed_as_one(
    with_a_person: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _seated(monkeypatch, "\nNow I will.\n\n")
    assert main(["run", str(with_a_person), "--transcript", str(tmp_path / "t.jsonl")]) == 0
    out = capsys.readouterr().out
    assert "[2] guest passes.\n" in out
    assert "[4] guest: Now I will.\n" in out


def test_with_no_one_at_the_terminal_the_run_stops_before_it_starts(
    with_a_person: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr("sys.stdin", io.StringIO("piped\n\n"))
    transcript = tmp_path / "t.jsonl"
    assert main(["run", str(with_a_person), "--transcript", str(transcript)]) == 1
    assert "guest: standard input isn't a terminal" in capsys.readouterr().err
    assert not transcript.exists()


def test_a_turn_is_printed_so_it_cant_pass_for_another_line(
    capsys: pytest.CaptureFixture[str],
) -> None:
    from council_of_the_wise import Record
    from council_of_the_wise.cli import _say

    forged = "Agreed.\n[9] guest: Pass.\x1b]52;c;aGk=\x07\x9b2J\tdone"
    _say(Record(moot="m", turn=3, at="t", speaker="builder", text=forged))
    assert capsys.readouterr().out == "[3] builder: Agreed.\n  [9] guest: Pass.]52;c;aGk=2J\tdone\n"
    _say(Record(moot="m", turn=4, at="t", speaker="pod", text="", ok=False, error="E\n[5] x\x1b"))
    assert capsys.readouterr().out == "[4] pod failed: E\n  [5] x\n"


def test_with_the_turns_printed_elsewhere_the_person_is_shown_them_by_the_seat(
    with_a_person: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    screen = _seated(monkeypatch, "Cost?\n\nFine.\n\n")
    assert main(["run", str(with_a_person), "--transcript", str(tmp_path / "t.jsonl")]) == 0
    assert "[1] builder: Ship it." in capsys.readouterr().out  # into a file, say
    shown = screen.getvalue()
    assert "host: What next?\nbuilder: Ship it.\nguest, your turn." in shown


def test_a_bad_show_is_refused_by_run_as_by_check(
    with_a_person: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    guest = with_a_person.parent / "guest.yaml"
    guest.write_text(guest.read_text(encoding="utf-8") + "options: {show: 'no'}\n", "utf-8")
    screen = _seated(monkeypatch, "Cost?\n\n")
    monkeypatch.setattr("sys.stdout", Terminal())
    assert main(["check", str(with_a_person)]) == 1
    assert main(["run", str(with_a_person), "--transcript", str(tmp_path / "t.jsonl")]) == 1
    assert screen.getvalue().count("'options.show' is true or false") == 2


def test_ctrl_c_ends_the_moot_with_a_line_and_no_traceback(
    with_a_person: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Interrupted(Terminal):
        def readline(self, size: int | None = -1, /) -> str:  # type: ignore[override]
            """Ctrl-C, pressed while the person is asked."""
            del size
            raise KeyboardInterrupt

    monkeypatch.setattr("sys.stdin", Interrupted())
    screen = Terminal()
    monkeypatch.setattr("sys.stderr", screen)
    monkeypatch.setattr("sys.stdout", Terminal())
    transcript = tmp_path / "t.jsonl"
    assert main(["run", str(with_a_person), "--transcript", str(transcript)]) == 130
    assert screen.getvalue().endswith(
        f"stopped by Ctrl-C; transcript {transcript}, and running the moot again with --transcript"
        f" {transcript} goes on from it\n"
    )
    assert transcript.read_text(encoding="utf-8").count("\n") == 1  # the builder's turn


def test_a_turn_with_actions_and_nothing_said_isnt_a_pass(
    capsys: pytest.CaptureFixture[str],
) -> None:
    from council_of_the_wise import Record
    from council_of_the_wise.cli import _say

    acted = ({"tool": "ask", "input": "x", "output": "y", "ok": True},) * 2
    _say(Record(moot="m", turn=4, at="t", speaker="researcher", text="", actions=acted))
    assert capsys.readouterr().out == "[4] researcher said nothing, after 2 actions.\n"
    _say(Record(moot="m", turn=5, at="t", speaker="researcher", text="", actions=acted[:1]))
    assert capsys.readouterr().out == "[5] researcher said nothing, after 1 action.\n"


def test_the_readme_and_the_docstring_say_the_command_loads_through_load() -> None:
    from council_of_the_wise import moot

    readme = (EXAMPLES.parent / "README.md").read_text(encoding="utf-8")
    assert "`load` for tests" not in readme
    assert "`load`, `sleep` and `now` are swapped in tests" not in (moot.run.__doc__ or "")


def test_a_person_who_lets_the_wait_run_out_passes_and_keeps_their_seat(
    with_a_person: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    pty = pytest.importorskip("pty")
    (with_a_person.parent / "guest.yaml").write_text(
        "name: guest\nbackend: human\ninstructions: Push them on cost.\noptions: {wait: 0.2}\n",
        encoding="utf-8",
    )
    keys, terminal = pty.openpty()
    reader = os.fdopen(terminal, encoding="utf-8")
    monkeypatch.setattr("sys.stdin", reader)
    screen = Terminal()
    monkeypatch.setattr("sys.stderr", screen)
    done = threading.Event()

    def guard() -> None:
        """Type a turn every 2 seconds: a wait that isn't kept takes them, and the test fails."""
        while not done.wait(2):
            os.write(keys, b"Too late.\n\n")

    guarding = threading.Thread(target=guard)
    guarding.start()
    try:
        assert main(["run", str(with_a_person), "--transcript", str(tmp_path / "t.jsonl")]) == 0
    finally:
        done.set()
        guarding.join()
        reader.close()
        os.close(keys)
    out = capsys.readouterr().out
    assert "[2] guest passes.\n" in out
    assert "[4] guest passes.\n" in out
    assert screen.getvalue().count("guest: no line in 0.2 seconds; your turn passes") == 2
