"""Run one moot with its judge and without, a few times each, and grade where each run ended.

    uv run python scripts/judge_compare.py examples/judged/moot.yaml --runs 3 --out <folder>

The moot file names a judge; a run without one is the same moot with the judge taken out. The arms
take turns, judged then unjudged, each run writing its transcript in the out folder. A judge's line
takes a turn, so the unjudged run of each pair is held to the seat turns its judged run had: both
end on the same seat, after as many of the seats' turns. Each run starts from its own copy of the
moot's shared folder, the draft in it, so no run reads what another left.

A grader, an agent of its own, reads each run's question and the last thing each seat said, without
the judge's lines and without being told which arm it's reading, and scores how nearly the end
answers the question. A run that didn't run to its turn limit, or had a turn fail, is graded and
reported but left out of the means; one with nothing said isn't graded. `report.md` in the out
folder has each run and each arm's mean, written again after every run. Every seat, the judge and
the grader make real model calls when their backends do.
"""

from __future__ import annotations

import argparse
import dataclasses
import re
import shutil
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from agent_commons import Agent, Message
from agent_commons import load as load_agent

from council_of_the_wise.moot import Loader, StoppedBy, run
from council_of_the_wise.spec import MootSpec, read_moot
from council_of_the_wise.transcript import Record, Transcript

ROOT = Path(__file__).resolve().parents[1]
GRADER = ROOT / "examples" / "judged" / "agents" / "grader.yaml"
ARMS = ("judged", "unjudged")

ASK = """\
A group of agents was asked the question below. After it is the last thing each of them said
when the conversation stopped. Score from 0 to 10 how nearly where they ended answers the question:
10 is a clear answer to exactly what was asked, that they agree on; 0 is talk about something else.
Reply with `Score: <n>` on the first line, then one sentence saying why.

The question: {question}

Where they ended:

{ended}
"""

_MARK = r"[\s*_`>#-]*"  # Markdown a model puts around a tag: **Score:**, `Score: 8`, - Score:
_SCORE = re.compile(
    rf"^{_MARK}score{_MARK}:{_MARK}(\d+(?:\.\d+)?)(?:{_MARK}(?:/|out of|of){_MARK}10)?{_MARK}",
    re.IGNORECASE | re.MULTILINE,
)


@dataclass(frozen=True)
class Result:
    """One run, graded."""

    arm: str
    run: int
    score: float | None  # None when it wasn't graded, the grader gave none, or one off the scale
    why: str
    seat_turns: int  # the turns the seats said something in
    judge_turns: int  # the judge's: each line it wrote, and each read that failed
    ended: StoppedBy
    failed: int  # the run's failed turns

    @property
    def whole(self) -> bool:
        """Whether the run ran to its turn limit with no turn failing: only these are averaged."""
        return self.ended == "turns" and self.failed == 0


def without_judge(spec: MootSpec) -> MootSpec:
    """The same moot with no judge."""
    return dataclasses.replace(spec, judge=None)


def for_run(spec: MootSpec, folder: Path) -> MootSpec:
    """The moot with a shared folder of the run's own, a copy of the moot's, the draft in it."""
    if spec.shared is None:
        return spec
    if spec.shared.is_dir():
        shutil.copytree(spec.shared, folder)
    else:
        folder.mkdir(parents=True)
    draft = None if spec.draft is None else folder / spec.draft.relative_to(spec.shared)
    return dataclasses.replace(spec, shared=folder, draft=draft)


def final_round(records: Sequence[Record]) -> list[Record]:
    """The last turn each seat said something in, in the order they were said; no judge's."""
    last: dict[str, Record] = {}
    for record in records:
        if record.ok and not record.judge:
            last[record.speaker] = record
    return sorted(last.values(), key=lambda record: record.turn)


def score_of(text: str) -> float | None:
    """The grader's score, 0 to 10; None when there's none or it's off the scale."""
    found = _SCORE.search(text)
    if found is None:
        return None
    score = float(found.group(1))
    if score > 10:
        return None
    return int(score) if score.is_integer() else score


def _why(text: str) -> str:
    """The grader's reason in a line: its reply without the score's line."""
    rest = _SCORE.sub("", text, count=1)
    return " ".join(rest.split()).replace("|", "/") or "no reason given"


def _grade(question: str, records: Sequence[Record], grader: Agent) -> tuple[float | None, str]:
    """The grader's score and its reason; a grade that fails says so, and the runs go on."""
    said = final_round(records)
    if not said:
        return None, "nothing to grade"
    ended = "\n\n".join(f"{r.speaker}: {r.text}" for r in said)
    try:
        graded = grader.run([Message("host", ASK.format(question=question, ended=ended))]).text
    except Exception as error:  # a backend's, so anything it raises is a failed grade
        return None, " ".join(f"grading failed: {type(error).__name__}: {error}".split())
    return score_of(graded), _why(graded)


def _grader(path: Path, load: Loader) -> Agent:
    """The grader, loaded and its backend checked before any turn is spent."""
    try:
        grader = load(path)
        check = getattr(grader.backend, "check", None)
        if callable(check):
            check(grader.spec, ())
    except Exception as error:  # a plugin's, so anything it raises is its refusal
        raise ValueError(f"the grader {path} can't run: {type(error).__name__}: {error}") from error
    return grader


def compare(
    moot: Path, *, runs: int, out: Path, grader: Path = GRADER, load: Loader = load_agent
) -> list[Result]:
    """Run the moot `runs` times in each arm, the arms taking turns, and grade every run."""
    spec = read_moot(moot)
    if spec.judge is None:
        raise ValueError(f"{moot} has no judge: there's nothing to compare")
    taken = sorted(out.glob("*.jsonl")) if out.is_dir() else []
    if taken:
        raise ValueError(f"{out} already holds transcripts ({taken[0].name}); name a new folder")
    grading = _grader(grader, load)
    out.mkdir(parents=True, exist_ok=True)
    arms = {"judged": spec, "unjudged": without_judge(spec)}
    results: list[Result] = []
    for number in range(1, runs + 1):
        seat_turns: int | None = None  # the judged run's, which its unjudged pair is held to
        for arm in ARMS:
            name = f"{arm}-{number}"
            transcript = Transcript(out / f"{name}.jsonl")
            mine = for_run(arms[arm], out / f"{name}-shared")
            outcome = run(mine, transcript, load=load, pace=0, turns=seat_turns)
            records = list(transcript)
            seats = sum(1 for r in records if not r.judge)
            if arm == "judged":
                seat_turns = seats
            score, why = _grade(spec.opening, records, grading)
            results.append(
                Result(
                    arm=arm,
                    run=number,
                    score=score,
                    why=why,
                    seat_turns=seats,
                    judge_turns=sum(1 for r in records if r.judge),
                    ended=outcome.stopped_by,
                    failed=outcome.failed,
                )
            )
            (out / "report.md").write_text(report(spec.opening, results))
    return results


def _shown(score: float | None) -> str:
    return "none" if score is None else f"{score:g}"


def _mean(arm: str, results: Sequence[Result]) -> str:
    mine = [r for r in results if r.arm == arm]
    scores = [r.score for r in mine if r.whole and r.score is not None]
    graded = f"{len(scores)} graded whole run{'' if len(scores) == 1 else 's'} of {len(mine)}"
    mean = f"{sum(scores) / len(scores):.1f}" if scores else "none"
    return f"{arm.capitalize()}: {mean} from {graded}"


def _ended(result: Result) -> str:
    if result.whole:
        return "whole"
    failed = f", {result.failed} failed" if result.failed else ""
    return f"{result.ended}{failed}"


def report(question: str, results: Sequence[Result]) -> str:
    """Each run and each arm's mean, in Markdown."""
    rows = [
        f"| {r.arm} | {r.run} | {_shown(r.score)} | {r.seat_turns} | {r.judge_turns} "
        f"| {_ended(r)} | {r.why} |"
        for r in results
    ]
    return "\n".join(
        [
            "# The Judge Compared",
            "",
            f"The question: {' '.join(question.split())}",
            "",
            "| Arm | Run | Score | Seat turns | Judge turns | Ended | Why |",
            "|---|---|---|---|---|---|---|",
            *rows,
            "",
            *(f"- {_mean(arm, results)}" for arm in ARMS),
            "",
            "Only whole runs are averaged: those that ran to their turn limit, no turn failing.",
            "",
        ]
    )


def _at_least_one(text: str) -> int:
    count = int(text)
    if count < 1:
        raise argparse.ArgumentTypeError("at least one run in each arm")
    return count


def main(argv: Sequence[str], *, load: Loader = load_agent) -> int:
    """Compare, and show the report written in the out folder. Returns the exit code."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("moot", type=Path, help="a moot file that names a judge")
    parser.add_argument(
        "--runs", type=_at_least_one, default=3, help="runs in each arm (default 3)"
    )
    parser.add_argument("--out", type=Path, required=True, help="a new folder for the transcripts")
    parser.add_argument("--grader", type=Path, default=GRADER, help="the grader's agent file")
    args = parser.parse_args(argv)
    try:
        results = compare(args.moot, runs=args.runs, out=args.out, grader=args.grader, load=load)
    except (ValueError, LookupError, OSError, RuntimeError) as error:
        sys.stderr.write(f"{error}\n")
        return 2
    sys.stdout.write(report(read_moot(args.moot).opening, results))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
