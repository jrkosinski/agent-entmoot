"""The `agent-entmoot` command: check a moot, run it, render its transcript."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from agent_commons import BackendUnavailable, SpecError, UnknownBackend
from opentelemetry import context as otel_context

from .moot import Outcome, participants_of, run
from .spec import MootSpecError, read_moot
from .tracing import exporting, started_in
from .transcript import Record, Transcript, render

CANNOT_RUN = (MootSpecError, SpecError, UnknownBackend, BackendUnavailable, ValueError, OSError)


def _check(path: str) -> int:
    """Read the moot, load its agents and ask each backend whether it can run them."""
    try:
        spec = read_moot(path)
        names = participants_of(spec)
    except CANNOT_RUN as error:
        print(f"{path}: {error}", file=sys.stderr)
        return 1
    print(
        f"{spec.name}: {', '.join(names)}; {spec.order}, pace {spec.pace:g}s, "
        f"at most {spec.stop.turns} turns"
    )
    return 0


def _say(record: Record) -> None:
    if record.ok:
        print(f"[{record.turn}] {record.speaker}: {record.text}")
    elif record.unseated:
        print(f"[{record.turn}] {record.speaker} failed, and loses its seat: {record.error}")
    else:
        print(f"[{record.turn}] {record.speaker} failed: {record.error}")


def _run(path: str, out: str | None, turns: int | None, pace: float | None, quiet: bool) -> int:
    token = otel_context.attach(started_in())
    try:
        spec = read_moot(path)
        transcript = Transcript(Path(out) if out else Path(f"{spec.name}.jsonl"))
        with exporting() as tracer:
            watch = None if quiet else _say
            outcome = run(spec, transcript, watch=watch, turns=turns, pace=pace, tracer=tracer)
    except CANNOT_RUN as error:
        print(f"{path}: {error}", file=sys.stderr)
        return 1
    finally:
        otel_context.detach(token)
    print(_summary(outcome, transcript.path), file=sys.stderr)
    return 0


def _summary(outcome: Outcome, transcript: Path) -> str:
    """The run's closing line: how many turns, how many failed, who lost a seat, why it stopped."""
    lost = ""
    if outcome.unseated:
        names = outcome.unseated
        who = names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"
        lost = f", {who} lost {'its seat' if len(names) == 1 else 'their seats'}"
    return (
        f"{outcome.turns} turns, {outcome.failed} failed{lost}, stopped by {outcome.stopped_by}; "
        f"transcript {transcript}"
    )


def _render(path: str, out: str | None) -> int:
    if not Path(path).is_file():
        print(f"{path}: no such transcript", file=sys.stderr)
        return 1
    text = render(Transcript(Path(path)))
    if out:
        Path(out).write_text(text, encoding="utf-8")
    else:
        print(text, end="")
    return 0


def parser() -> argparse.ArgumentParser:
    """The command line."""
    top = argparse.ArgumentParser(prog="agent-entmoot", description=__doc__)
    commands = top.add_subparsers(dest="command", required=True)
    check = commands.add_parser(
        "check", help="read a moot, load its participants and ask each backend whether it can run"
    )
    check.add_argument("moot", help="the moot file")
    run_ = commands.add_parser("run", help="hold the moot, printing each turn")
    run_.add_argument("moot", help="the moot file")
    run_.add_argument("--transcript", help="where the JSONL goes (default: <name>.jsonl here)")
    run_.add_argument("--turns", type=int, help="at most this many turns, overriding the spec")
    run_.add_argument("--pace", type=float, help="seconds between turns, overriding the spec")
    run_.add_argument("--quiet", action="store_true", help="don't print the turns")
    rend = commands.add_parser("render", help="write a transcript as Markdown")
    rend.add_argument("transcript", help="the JSONL file")
    rend.add_argument("-o", "--out", help="the Markdown file (default: standard output)")
    return top


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command line. Returns the exit code."""
    args = parser().parse_args(argv)
    if args.command == "check":
        return _check(args.moot)
    if args.command == "run":
        return _run(args.moot, args.transcript, args.turns, args.pace, args.quiet)
    return _render(args.transcript, args.out)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
