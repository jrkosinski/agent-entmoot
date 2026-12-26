"""The `council` command: check a moot, run it, render its transcript, or serve the bench."""

from __future__ import annotations

import argparse
import os
import re
import sys
from collections.abc import Callable, Sequence
from dataclasses import replace
from pathlib import Path
from types import MappingProxyType
from typing import TextIO

from agent_commons import Agent, BackendUnavailable, SpecError, UnknownBackend, agent_from
from agent_commons import load as load_agent
from opentelemetry import context as otel_context

from .moot import Outcome, earlier_turns, ended, participants_of, run
from .spec import MootSpec, MootSpecError, read_moot
from .tracing import exporting, started_in
from .transcript import Record, Transcript, render

CANNOT_RUN = (MootSpecError, SpecError, UnknownBackend, BackendUnavailable, ValueError, OSError)
CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")  # all but tab and newline


def _beside(path: str, spec: MootSpec) -> Path:
    """Where a moot's transcript goes when none is named: beside the moot file, by its name."""
    return Path(path).parent / f"{spec.name}.jsonl"


def _turns(count: int) -> str:
    return f"{count} turn{'' if count == 1 else 's'}"


def _writable(path: Path) -> bool:
    """Whether the file can be written, or made in the nearest folder there is on its way."""
    if path.exists():
        return os.access(path, os.W_OK)
    folder = path.parent
    while not folder.exists() and folder != folder.parent:
        folder = folder.parent
    return os.access(folder, os.W_OK)


def _going_on(spec: MootSpec, transcript: Path, earlier: Sequence[Record]) -> str:
    """What check says of the turns a run would go on from."""
    if not earlier:
        return ""
    has = f"; {transcript} has {_turns(earlier[-1].turn)}"
    done = ended(spec, earlier, spec.stop.turns)
    if done == "phrase":
        return f"{has} and ended at its phrase: move it to start over"
    if done == "turns":
        return f"{has}, its turn limit: raise the limit, or move it to start over"
    return f"{has}, and a run goes on from there"


def _check(path: str, out: str | None) -> int:
    """Read the moot, load its agents and ask each backend whether it can run them."""
    try:
        spec = read_moot(path)
        names = participants_of(spec)
        transcript = Transcript(Path(out) if out else _beside(path, spec))
        earlier = earlier_turns(spec, transcript)
        if not _writable(transcript.path):
            raise ValueError(f"{transcript.path} can't be written")
    except CANNOT_RUN as error:
        print(f"{path}: {error}", file=sys.stderr)
        return 1
    going_on = _going_on(spec, transcript.path, earlier)
    judged = (
        f", read by {spec.judge.name} every {spec.judge.every} turns"
        if spec.judge is not None
        else ""
    )
    blind = ", the first round blind" if spec.blind_first_round else ""
    print(
        f"{spec.name}: {', '.join(names)}; {spec.order}, pace {spec.pace:g}s, "
        f"at most {spec.stop.turns} turns{judged}{blind}{going_on}"
    )
    return 0


def _printable(text: str) -> str:
    """Text as the terminal gets it: later lines indented, the terminal's codes taken out.

    No line break in a turn can then start a line that looks like another turn's, and no turn can
    work the terminal a person may be reading. A line the terminal wraps isn't indented.
    """
    return CONTROL.sub("", text).replace("\n", "\n  ")


def _say(record: Record) -> None:
    turn = f"[{record.turn}] {_printable(record.speaker)}"
    acted = len(record.actions)
    if record.ok and record.text:
        print(f"{turn}: {_printable(record.text)}")
    elif record.ok and acted:
        print(f"{turn} said nothing, after {acted} action{'s' if acted > 1 else ''}.")
    elif record.ok:
        print(f"{turn} passes.")
    elif record.unseated:
        print(f"{turn} failed, and loses its seat: {_printable(record.error or '')}")
    else:
        print(f"{turn} failed: {_printable(record.error or '')}")


def _terminal(stream: TextIO | None) -> bool:
    try:
        return stream is not None and stream.isatty()
    except (ValueError, OSError):  # closed
        return False


def _printed_for(path: Path) -> Agent:
    """A participant's agent; a person's is told not to show them the turns this command prints.

    A `show` that isn't true or false is left for the backend's check to refuse.
    """
    agent = load_agent(path)
    if agent.spec.backend != "human" or not isinstance(agent.spec.options.get("show", True), bool):
        return agent
    options = MappingProxyType({**agent.spec.options, "show": False})
    return agent_from(replace(agent.spec, options=options), using=agent.backend)


def _resumed(spec: MootSpec, transcript: Path) -> Callable[[Sequence[Record]], None]:
    """What prints the last round of the turns already taken, and where the rest are."""

    def recap(earlier: Sequence[Record]) -> None:
        shown = earlier[-len(spec.participants) :]
        for record in shown:
            _say(record)
        said = f"resumed after turn {earlier[-1].turn}"
        hidden = earlier[: len(earlier) - len(shown)]
        if hidden:
            first, last = hidden[0].turn, hidden[-1].turn
            where = f"turn {first} is" if first == last else f"turns {first} to {last} are"
            said += f"; {where} in {transcript}"
        sys.stdout.flush()
        print(said, file=sys.stderr)

    return recap


def _opening(spec: MootSpec) -> Callable[[], None]:
    """What prints the opening, as turn 0, once the moot is sure to run."""
    return lambda: print(f"[0] {_printable(spec.host)}: {_printable(spec.opening)}")


def _run(path: str, out: str | None, turns: int | None, pace: float | None, quiet: bool) -> int:
    token = otel_context.attach(started_in())
    transcript: Transcript | None = None
    try:
        spec = read_moot(path)
        transcript = Transcript(Path(out) if out else _beside(path, spec))
        with exporting() as tracer:
            if quiet:
                outcome = run(spec, transcript, turns=turns, pace=pace, tracer=tracer)
            else:
                outcome = run(
                    spec,
                    transcript,
                    # A person reads the printed turns only when they reach the terminal.
                    load=_printed_for if _terminal(sys.stdout) else load_agent,
                    watch=_say,
                    opened=_opening(spec),
                    resumed=_resumed(spec, transcript.path),
                    turns=turns,
                    pace=pace,
                    tracer=tracer,
                )
    except CANNOT_RUN as error:
        print(f"{path}: {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        kept = ""
        if transcript is not None:
            again = f" with --transcript {transcript.path}" if out else ""
            kept = (
                f"; transcript {transcript.path}, and running the moot again{again} goes on from it"
            )
        print(f"stopped by Ctrl-C{kept}", file=sys.stderr)
        return 130
    finally:
        otel_context.detach(token)
    print(_summary(outcome, transcript.path), file=sys.stderr)
    if outcome.resumed_after and outcome.turns == outcome.resumed_after:
        more = "raise the turn limit, or " if outcome.stopped_by == "turns" else ""
        print(
            f"Nothing was left to take: {more}move the transcript to start over.", file=sys.stderr
        )
    return 0


def _summary(outcome: Outcome, transcript: Path) -> str:
    """The run's closing line: the turns, the failed, who lost a seat, why it ended, any resume."""
    lost = ""
    if outcome.unseated:
        names = outcome.unseated
        who = names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"
        lost = f", {who} lost {'its seat' if len(names) == 1 else 'their seats'}"
    resumed = f", resumed after turn {outcome.resumed_after}" if outcome.resumed_after else ""
    return (
        f"{_turns(outcome.turns)}, {outcome.failed} failed{lost}, stopped by {outcome.stopped_by}"
        f"{resumed}; transcript {transcript}"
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
    top = argparse.ArgumentParser(prog="council", description=__doc__)
    commands = top.add_subparsers(dest="command", required=True)
    check = commands.add_parser(
        "check", help="read a moot, load its participants and ask each backend whether it can run"
    )
    check.add_argument("moot", help="the moot file")
    check.add_argument(
        "--transcript", help="the transcript a run would go on from (default: as run's)"
    )
    run_ = commands.add_parser("run", help="hold the moot, printing each turn")
    run_.add_argument("moot", help="the moot file")
    run_.add_argument(
        "--transcript",
        help="where the JSONL goes, and what a run goes on from (default: <name>.jsonl beside the "
        "moot file)",
    )
    run_.add_argument(
        "--turns",
        type=int,
        help="at most this many turns in the conversation, the transcript's turns included, "
        "overriding the spec",
    )
    run_.add_argument("--pace", type=float, help="seconds between turns, overriding the spec")
    run_.add_argument("--quiet", action="store_true", help="don't print the turns")
    rend = commands.add_parser("render", help="write a transcript as Markdown")
    rend.add_argument("transcript", help="the JSONL file")
    rend.add_argument("-o", "--out", help="the Markdown file (default: standard output)")
    bench = commands.add_parser(
        "ui", help="serve the bench, a page on this machine for running moots and taking a seat"
    )
    bench.add_argument("moot", nargs="?", help="a moot file to show first")
    bench.add_argument("--port", type=int, default=8765, help="the port (default: 8765)")
    bench.add_argument(
        "--no-browser", action="store_true", help="print the page's address without opening it"
    )
    return top


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command line. Returns the exit code."""
    args = parser().parse_args(argv)
    if args.command == "check":
        return _check(args.moot, args.transcript)
    if args.command == "run":
        return _run(args.moot, args.transcript, args.turns, args.pace, args.quiet)
    if args.command == "ui":
        from . import ui  # the bench imports this module

        return ui.main(args.moot, args.port, not args.no_browser)
    return _render(args.transcript, args.out)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
