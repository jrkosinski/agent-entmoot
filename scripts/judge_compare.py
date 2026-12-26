"""Run one moot with its judge and without, a few times each, and grade where each run ended.

    uv run python scripts/judge_compare.py examples/judged/moot.yaml --runs 3 --out <folder>

The moot file names a judge; the runs without one are the same moot with the judge taken out and
nothing else changed. The arms take turns, judged then unjudged, each run writing its transcript in
the out folder. Then a grader, an agent of its own, reads each run's question and the last thing
each seat said, without the judge's lines and without being told which arm it's reading, and scores
how nearly the end answers the question. `report.md` in the out folder has each run and each arm's
mean. Every seat, the judge and the grader make real model calls when their backends do.
"""

from __future__ import annotations

import argparse
import dataclasses
import re
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from agent_commons import Message
from agent_commons import load as load_agent

from council_of_the_wise.moot import Loader, run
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

_SCORE = re.compile(r"^\s*score:\s*(\d+)\b", re.IGNORECASE | re.MULTILINE)


@dataclass(frozen=True)
class Result:
    """One run, graded."""

    arm: str
    run: int
    score: int | None  # None when the grader gave none, or one off the scale
    why: str
    judge_lines: int  # the lines the judge wrote: each read that didn't pass
    turns: int


def without_judge(spec: MootSpec) -> MootSpec:
    """The same moot with no judge."""
    return dataclasses.replace(spec, judge=None)


def final_round(records: Sequence[Record]) -> list[Record]:
    """The last turn each seat said something in, in the order they were said; no judge's."""
    last: dict[str, Record] = {}
    for record in records:
        if record.ok and not record.judge:
            last[record.speaker] = record
    return sorted(last.values(), key=lambda record: record.turn)


def score_of(text: str) -> int | None:
    """The grader's score, 0 to 10; None when there's none or it's off the scale."""
    found = _SCORE.search(text)
    if found is None:
        return None
    score = int(found.group(1))
    return score if score <= 10 else None


def _why(text: str) -> str:
    """The grader's reason in a line: its reply without the score line."""
    rest = _SCORE.sub("", text, count=1)
    return " ".join(rest.split()).replace("|", "/") or "no reason given"


def _grade(question: str, records: Sequence[Record], grader: Path, load: Loader) -> str:
    ended = "\n\n".join(f"{r.speaker}: {r.text}" for r in final_round(records))
    asked = ASK.format(question=question, ended=ended)
    return load(grader).run([Message("host", asked)]).text


def compare(
    moot: Path, *, runs: int, out: Path, grader: Path = GRADER, load: Loader = load_agent
) -> list[Result]:
    """Run the moot `runs` times in each arm, the arms taking turns, and grade every run."""
    spec = read_moot(moot)
    if spec.judge is None:
        raise ValueError(f"{moot} has no judge: there's nothing to compare")
    taken = sorted(out.glob("*.jsonl")) if out.exists() else []
    if taken:
        raise ValueError(f"{out} already holds transcripts ({taken[0].name}); name a new folder")
    out.mkdir(parents=True, exist_ok=True)
    arms = {"judged": spec, "unjudged": without_judge(spec)}
    results = []
    for number in range(1, runs + 1):
        for arm in ARMS:
            transcript = Transcript(out / f"{arm}-{number}.jsonl")
            run(arms[arm], transcript, load=load, pace=0)
            records = list(transcript)
            graded = _grade(spec.opening, records, grader, load)
            results.append(
                Result(
                    arm=arm,
                    run=number,
                    score=score_of(graded),
                    why=_why(graded),
                    judge_lines=sum(1 for r in records if r.judge and r.ok and r.text),
                    turns=len(records),
                )
            )
    return results


def _mean(arm: str, results: Sequence[Result]) -> str:
    mine = [r for r in results if r.arm == arm]
    scores = [r.score for r in mine if r.score is not None]
    graded = f"{len(scores)} graded run{'' if len(scores) == 1 else 's'} of {len(mine)}"
    mean = f"{sum(scores) / len(scores):.1f}" if scores else "none"
    return f"{arm.capitalize()}: {mean} from {graded}"


def report(question: str, results: Sequence[Result]) -> str:
    """Each run and each arm's mean, in Markdown."""
    rows = [
        f"| {r.arm} | {r.run} | {'none' if r.score is None else r.score} | {r.judge_lines} "
        f"| {r.why} |"
        for r in results
    ]
    return "\n".join(
        [
            "# The Judge Compared",
            "",
            f"The question: {' '.join(question.split())}",
            "",
            "| Arm | Run | Score | Judge lines | Why |",
            "|---|---|---|---|---|",
            *rows,
            "",
            *(f"- {_mean(arm, results)}" for arm in ARMS),
            "",
        ]
    )


def main(argv: Sequence[str], *, load: Loader = load_agent) -> int:
    """Compare, write `report.md` in the out folder and show it. Returns the exit code."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("moot", type=Path, help="a moot file that names a judge")
    parser.add_argument("--runs", type=int, default=3, help="runs in each arm (default 3)")
    parser.add_argument("--out", type=Path, required=True, help="a new folder for the transcripts")
    parser.add_argument("--grader", type=Path, default=GRADER, help="the grader's agent file")
    args = parser.parse_args(argv)
    try:
        results = compare(args.moot, runs=args.runs, out=args.out, grader=args.grader, load=load)
    except ValueError as error:
        sys.stderr.write(f"{error}\n")
        return 2
    text = report(read_moot(args.moot).opening, results)
    (args.out / "report.md").write_text(text)
    sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
