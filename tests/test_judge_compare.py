"""The judge comparison: the same moot run with its judge and without, each end graded blind."""

from pathlib import Path

import pytest

from council_of_the_wise.spec import read_moot
from council_of_the_wise.transcript import Record
from judge_compare import Result, compare, final_round, main, report, score_of, without_judge

SEAT = "name: {name}\nbackend: scripted\ninstructions: Talk.\noptions:\n  lines: [{lines}]\n"


def _moot(folder: Path, *, judge: bool = True) -> Path:
    for name, lines in (
        ("planner", '"Recipes, search, sharing."'),
        ("wanderer", '"What about the weather?"'),
        ("judge", '"Back to the three features."'),
        ("grader", '"Score: 7\\nIt names three features, and the wanderer is still off."'),
    ):
        (folder / f"{name}.yaml").write_text(SEAT.format(name=name, lines=lines))
    judged = "judge: {agent: judge.yaml, every: 2}\n" if judge else ""
    moot = folder / "moot.yaml"
    moot.write_text(
        "name: tiny\nopening: Pick three features.\norder: round-robin\npace: 0\n"
        "stop: {turns: 6}\nshared: false\nparticipants:\n"
        "  - agent: planner.yaml\n  - agent: wanderer.yaml\n" + judged
    )
    return moot


def _record(turn: int, speaker: str, *, judge: bool = False, ok: bool = True) -> Record:
    return Record(moot="m", turn=turn, at="", speaker=speaker, text=speaker, ok=ok, judge=judge)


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
        ("Score: 14", None),
        ("No score here", None),
    ],
)
def test_score_of(text: str, score: int | None) -> None:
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
    assert sorted(p.name for p in out.iterdir()) == [
        "judged-1.jsonl",
        "judged-2.jsonl",
        "unjudged-1.jsonl",
        "unjudged-2.jsonl",
    ]
    judged, unjudged = results[0], results[1]
    assert judged.judge_lines > 0
    assert unjudged.judge_lines == 0


def test_compare_refuses_a_moot_with_no_judge(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="no judge"):
        compare(_moot(tmp_path, judge=False), runs=1, out=tmp_path / "out", grader=tmp_path)


def test_compare_refuses_an_out_folder_that_has_transcripts(tmp_path: Path) -> None:
    out = tmp_path / "out"
    out.mkdir()
    (out / "judged-1.jsonl").write_text("")
    with pytest.raises(ValueError, match="already"):
        compare(_moot(tmp_path), runs=1, out=out, grader=tmp_path / "grader.yaml")


def test_the_report_gives_each_run_and_each_arms_mean() -> None:
    results = [
        Result("judged", 1, 8, "on it", 2, 12),
        Result("unjudged", 1, 4, "wandered", 0, 12),
        Result("judged", 2, None, "no score given", 1, 12),
        Result("unjudged", 2, 6, "half", 0, 12),
    ]
    text = report("Pick three.", results)
    assert "| judged | 1 | 8 | 2 | on it |" in text
    assert "| judged | 2 | none | 1 | no score given |" in text
    assert "Judged: 8.0 from 1 graded run of 2" in text
    assert "Unjudged: 5.0 from 2 graded runs of 2" in text


def test_main_writes_the_report_beside_the_transcripts(tmp_path: Path) -> None:
    moot = _moot(tmp_path)
    out = tmp_path / "out"
    code = main(
        [str(moot), "--runs", "1", "--out", str(out), "--grader", str(tmp_path / "grader.yaml")]
    )
    assert code == 0
    assert "| judged | 1 | 7 |" in (out / "report.md").read_text()
