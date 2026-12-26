"""The judge comparison: the same moot run with its judge and without, each end graded blind."""

from collections.abc import Sequence
from pathlib import Path

import pytest
from agent_commons import Agent, AgentSpec, Capability, Message, Turn, TurnFailed, agent_from, load

from conftest import failing_loader
from council_of_the_wise.moot import StoppedBy
from council_of_the_wise.spec import read_moot
from council_of_the_wise.transcript import Record
from judge_compare import (
    Result,
    compare,
    final_round,
    for_run,
    main,
    report,
    score_of,
    without_judge,
)

SEAT = "name: {name}\nbackend: scripted\ninstructions: Talk.\noptions:\n  lines: [{lines}]\n"
JUDGE_LINE = "Back to the three features."


def _moot(
    folder: Path,
    *,
    judge: bool = True,
    shared: str = "false",
    draft: str = "",
    on_error: str = "continue",
) -> Path:
    for name, lines in (
        ("planner", '"Recipes, search, sharing."'),
        ("skeptic", '"Prove it."'),
        ("wanderer", '"What about the weather?"'),
        ("judge", f'"{JUDGE_LINE}"'),
        ("grader", '"Score: 7\\nIt names three features, and the wanderer is still off."'),
    ):
        (folder / f"{name}.yaml").write_text(SEAT.format(name=name, lines=lines))
    judged = "judge: {agent: judge.yaml, every: 3}\n" if judge else ""
    moot = folder / "moot.yaml"
    moot.write_text(
        "name: tiny\nopening: Pick three features.\norder: round-robin\npace: 0\n"
        f"stop: {{turns: 8}}\non_error: {on_error}\nshared: {shared}\n{draft}"
        "participants:\n  - agent: planner.yaml\n  - agent: skeptic.yaml\n"
        "  - agent: wanderer.yaml\n" + judged
    )
    return moot


def _record(turn: int, speaker: str, *, judge: bool = False, ok: bool = True) -> Record:
    return Record(moot="m", turn=turn, at="", speaker=speaker, text=speaker, ok=ok, judge=judge)


def _result(
    arm: str,
    run: int,
    score: float | None,
    why: str,
    *,
    seat_turns: int = 12,
    judge_turns: int = 0,
    ended: StoppedBy = "turns",
    failed: int = 0,
) -> Result:
    return Result(arm, run, score, why, seat_turns, judge_turns, ended, failed)


class _Asked:
    """A grader's backend that keeps what it was asked and gives a score."""

    name = "asked"

    def __init__(self) -> None:
        self.asked: list[str] = []

    def run(
        self, spec: AgentSpec, messages: Sequence[Message], tools: Sequence[Capability]
    ) -> Turn:
        del spec, tools
        self.asked.append(messages[-1].content)
        return Turn(text="Score: 6\nClose.")


def test_without_judge_takes_the_judge_out_and_nothing_else(tmp_path: Path) -> None:
    spec = read_moot(_moot(tmp_path))
    plain = without_judge(spec)
    assert spec.judge is not None
    assert plain.judge is None
    assert (plain.opening, plain.participants, plain.stop) == (
        spec.opening,
        spec.participants,
        spec.stop,
    )


def test_the_final_round_is_the_last_turn_of_each_seat_without_the_judge() -> None:
    records = [
        _record(1, "a"),
        _record(2, "b"),
        _record(3, "judge", judge=True),
        _record(4, "a"),
        _record(5, "b", ok=False),
        _record(6, "judge", judge=True),
    ]
    # b's failed turn says nothing; its last word is turn 2
    assert [r.turn for r in final_round(records)] == [2, 4]


@pytest.mark.parametrize(
    ("text", "score"),
    [
        ("Score: 7\nwhy", 7),
        ("score:10", 10),
        ("Some preamble.\nScore: 3 of 10", 3),
        ("**Score: 8**\nwhy", 8),
        ("`Score: 8`", 8),
        ("Score: **8**", 8),
        ("**Score:** 8", 8),
        ("- Score: 5", 5),
        ("Score: 7.5", 7.5),
        ("Score: 7/10", 7),
        ("Score: 14", None),
        ("No score here", None),
    ],
)
def test_score_of(text: str, score: float | None) -> None:
    assert score_of(text) == score


def test_compare_runs_each_arm_in_turn_and_grades_each_end(tmp_path: Path) -> None:
    moot = _moot(tmp_path)
    out = tmp_path / "out"
    results = compare(moot, runs=2, out=out, grader=tmp_path / "grader.yaml")
    assert [(r.arm, r.run) for r in results] == [
        ("judged", 1),
        ("unjudged", 1),
        ("judged", 2),
        ("unjudged", 2),
    ]
    assert all(r.score == 7 for r in results)
    assert sorted(p.name for p in out.glob("*.jsonl")) == [
        "judged-1.jsonl",
        "judged-2.jsonl",
        "unjudged-1.jsonl",
        "unjudged-2.jsonl",
    ]
    judged, unjudged = results[0], results[1]
    assert judged.judge_turns > 0
    assert unjudged.judge_turns == 0


def test_the_unjudged_run_has_its_judged_pairs_seat_turns_and_closing_seat(
    tmp_path: Path,
) -> None:
    out = tmp_path / "out"
    judged, unjudged = compare(_moot(tmp_path), runs=1, out=out, grader=tmp_path / "grader.yaml")
    # after the 3rd seat turn; after the 6th, no seat's turn is left to hear it
    assert judged.judge_turns == 1
    assert unjudged.seat_turns == judged.seat_turns == 7  # unheld, it would take all 8

    def closing(name: str) -> str:
        lines = (out / name).read_text().splitlines()
        return [Record.from_json(line) for line in lines if '"judge": true' not in line][-1].speaker

    assert closing("unjudged-1.jsonl") == closing("judged-1.jsonl")


def test_each_run_starts_from_its_own_copy_of_the_shared_folder(tmp_path: Path) -> None:
    (tmp_path / "shared").mkdir()
    (tmp_path / "shared" / "plan.md").write_text("The plan as it began.")
    spec = read_moot(_moot(tmp_path, shared="shared", draft="draft: plan.md\n"))
    mine = for_run(spec, tmp_path / "out" / "judged-1-shared")
    assert mine.shared == tmp_path / "out" / "judged-1-shared"
    assert mine.draft == tmp_path / "out" / "judged-1-shared" / "plan.md"
    assert mine.draft.read_text() == "The plan as it began."
    (mine.draft).write_text("Changed by the run.")
    assert (tmp_path / "shared" / "plan.md").read_text() == "The plan as it began."


def test_a_moot_with_no_shared_folder_runs_with_none(tmp_path: Path) -> None:
    spec = read_moot(_moot(tmp_path))
    assert for_run(spec, tmp_path / "out" / "judged-1-shared") == spec


def test_a_failed_grade_is_reported_and_the_runs_go_on(tmp_path: Path) -> None:
    def grader_fails(path: Path) -> Agent:
        return failing_loader(path) if path.stem == "grader" else load(path)

    out = tmp_path / "out"
    results = compare(
        _moot(tmp_path), runs=2, out=out, grader=tmp_path / "grader.yaml", load=grader_fails
    )
    assert len(results) == 4
    assert all(r.score is None and r.why.startswith("grading failed") for r in results)
    assert "| unjudged | 2 |" in (out / "report.md").read_text()


def test_the_report_is_written_after_every_run(tmp_path: Path) -> None:
    out = tmp_path / "out"
    seen: list[str] = []

    def watching(path: Path) -> Agent:
        if path.stem == "planner" and (out / "report.md").exists():
            seen.append((out / "report.md").read_text())
        return load(path)

    compare(_moot(tmp_path), runs=1, out=out, grader=tmp_path / "grader.yaml", load=watching)
    assert any("| judged | 1 |" in text for text in seen)


def test_a_grader_that_cant_be_loaded_is_refused_before_any_turn(tmp_path: Path) -> None:
    out = tmp_path / "out"
    with pytest.raises(ValueError, match="grader"):
        compare(_moot(tmp_path), runs=1, out=out, grader=tmp_path / "gradr.yaml")
    assert not list(out.glob("*.jsonl")) if out.exists() else True


def test_a_run_that_stopped_on_an_error_isnt_graded_or_averaged(tmp_path: Path) -> None:
    def seats_fail(path: Path) -> Agent:
        return failing_loader(path) if path.stem == "planner" else load(path)

    out = tmp_path / "out"
    results = compare(
        _moot(tmp_path, on_error="stop"),
        runs=1,
        out=out,
        grader=tmp_path / "grader.yaml",
        load=seats_fail,
    )
    assert all(r.ended == "error" and r.score is None for r in results)
    assert all(r.why == "nothing to grade" for r in results)
    assert "Judged: none from 0 graded whole runs of 1" in (out / "report.md").read_text()


def test_the_grader_is_told_neither_the_arm_nor_the_judges_lines(tmp_path: Path) -> None:
    asked = _Asked()

    def grading(path: Path) -> Agent:
        agent = load(path)
        return agent_from(agent.spec, using=asked) if path.stem == "grader" else agent

    compare(
        _moot(tmp_path), runs=1, out=tmp_path / "out", grader=tmp_path / "grader.yaml", load=grading
    )
    assert len(asked.asked) == 2
    for prompt in asked.asked:
        assert JUDGE_LINE not in prompt
        assert "judged" not in prompt.lower()
        assert "Pick three features." in prompt


def test_compare_refuses_a_moot_with_no_judge(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="no judge"):
        compare(_moot(tmp_path, judge=False), runs=1, out=tmp_path / "out", grader=tmp_path)


def test_compare_refuses_an_out_folder_that_has_transcripts(tmp_path: Path) -> None:
    out = tmp_path / "out"
    out.mkdir()
    (out / "judged-1.jsonl").write_text("")
    with pytest.raises(ValueError, match="already"):
        compare(_moot(tmp_path), runs=1, out=out, grader=tmp_path / "grader.yaml")


def test_the_report_gives_each_run_and_each_arms_mean_of_whole_runs() -> None:
    results = [
        _result("judged", 1, 8, "on it", judge_turns=2, seat_turns=10),
        _result("unjudged", 1, 4, "wandered", seat_turns=10),
        _result("judged", 2, None, "no score given", judge_turns=1, seat_turns=11),
        _result("unjudged", 2, 6.5, "half", seat_turns=11),
        _result("judged", 3, 9, "stopped short", ended="error", failed=1),
    ]
    text = report("Pick three.", results)
    assert "| judged | 1 | 8 | 10 | 2 | whole | on it |" in text
    assert "| judged | 2 | none | 11 | 1 | whole | no score given |" in text
    assert "| unjudged | 2 | 6.5 | 11 | 0 | whole | half |" in text
    assert "| judged | 3 | 9 | 12 | 0 | error, 1 failed | stopped short |" in text
    assert "Judged: 8.0 from 1 graded whole run of 3" in text
    assert "Unjudged: 5.2 from 2 graded whole runs of 2" in text


def test_main_writes_the_report_beside_the_transcripts(tmp_path: Path) -> None:
    moot = _moot(tmp_path)
    out = tmp_path / "out"
    code = main(
        [str(moot), "--runs", "1", "--out", str(out), "--grader", str(tmp_path / "grader.yaml")]
    )
    assert code == 0
    assert "| judged | 1 | 7 |" in (out / "report.md").read_text()


@pytest.mark.parametrize("runs", ["0", "-1"])
def test_main_refuses_fewer_than_one_run(tmp_path: Path, runs: str) -> None:
    with pytest.raises(SystemExit):
        main([str(_moot(tmp_path)), "--runs", runs, "--out", str(tmp_path / "out")])


def test_main_says_why_when_the_out_folder_is_a_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "out"
    out.write_text("")
    code = main(
        [str(_moot(tmp_path)), "--out", str(out), "--grader", str(tmp_path / "grader.yaml")]
    )
    assert code == 2
    assert str(out) in capsys.readouterr().err


def test_main_says_why_when_a_turn_fails_past_the_moot(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def broken(path: Path) -> Agent:
        raise TurnFailed(f"{path.stem} can't start")

    code = main(
        [
            str(_moot(tmp_path)),
            "--out",
            str(tmp_path / "out"),
            "--grader",
            str(tmp_path / "grader.yaml"),
        ],
        load=broken,
    )
    assert code == 2
    assert "can't start" in capsys.readouterr().err
