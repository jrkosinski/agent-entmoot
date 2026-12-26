"""The scheduler: turns the participants at the pace, and writes each turn to the transcript."""

from __future__ import annotations

import os
import time
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime, timedelta
from itertools import pairwise
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from agent_commons import Agent, BackendUnavailable, Message, SpecError, agent_from
from agent_commons import load as load_agent
from opentelemetry import trace
from opentelemetry.trace import Status, StatusCode

from . import draft as drafting
from . import judge as judging
from . import roles, tracing
from . import shared as sharing
from .spec import MootSpec, Participant
from .transcript import FIELD_NAMES, Record, Transcript, kept

Loader = Callable[[Path], Agent]
Sleeper = Callable[[float], None]
Clock = Callable[[], datetime]
Watcher = Callable[[Record], None]
Recap = Callable[[Sequence[Record]], None]
Doing = Callable[[str, str], None]

StoppedBy = Literal["turns", "phrase", "error", "failures", "request", "time", "quiet"]

if TYPE_CHECKING:
    from .open_order import Door


class StopRequested(BaseException):
    """Stops the moot, raised by a participant's backend, `watch` or `sleep`.

    A BaseException: no turn records it as a failure. Raised in a turn, that turn isn't written, and
    it's the same speaker's when the moot goes on.
    """


class MootCannotRunError(ValueError):
    """Participants whose backends say they can't run, each named, one a line."""


@dataclass(frozen=True)
class Outcome:
    """How a run ended."""

    turns: int
    failed: int
    stopped_by: StoppedBy
    trace_id: str
    unseated: tuple[str, ...] = ()  # who lost their seats, in the order they lost them
    resumed_after: int = 0  # the last turn the transcript held when the run began


@dataclass(frozen=True)
class Seat:
    """A participant with its agent loaded."""

    participant: Participant
    agent: Agent

    @property
    def name(self) -> str:
        """The transcript's name for them: the participant's, else the agent's."""
        return self.participant.name or self.agent.name


def _seated(participant: Participant, load: Loader) -> Seat:
    agent = load(participant.agent)
    if participant.name and participant.name != agent.name:
        # A backend finds the agent's own messages by its name, so the agent takes the seat's.
        agent = agent_from(replace(agent.spec, name=participant.name), using=agent.backend)
    return Seat(participant, agent)


def seats_for(spec: MootSpec, load: Loader = load_agent) -> tuple[Seat, ...]:
    """Load every participant's agent, under the participant's name when the moot gives one.

    Names must be distinct; the transcript keys on them. With a shared folder, a pod seat that
    starts its own server is given it to write in.
    """
    seats = tuple(_seated(p, load) for p in spec.participants)
    if spec.shared is not None:
        seats = tuple(Seat(s.participant, sharing.writes_in(s.agent, spec.shared)) for s in seats)
    names = [s.name for s in seats]
    doubled = sorted({n for n in names if names.count(n) > 1})
    if doubled:
        raise ValueError(f"two participants share a name: {', '.join(doubled)}")
    if spec.host in names:
        raise ValueError(f"a participant has the host's name, {spec.host!r}")
    if spec.judge is not None and spec.judge.name in {*names, spec.host}:
        raise ValueError(f"the judge's name, {spec.judge.name!r}, is a participant's or the host's")
    for role in ("president", "scribe"):
        named = getattr(spec, role)
        if named is not None and named not in names:
            raise ValueError(f"the {role}, {named!r}, isn't one of the participants")
    return seats


def judges(spec: MootSpec, load: Loader = load_agent) -> tuple[Seat, ...]:
    """The judge, its agent loaded under the judge's name, as a seat out of the order; or none.

    A person can't judge: nothing asks them, at the terminal or the bench, out of the order.
    """
    if spec.judge is None:
        return ()
    judge = _seated(Participant(spec.judge.agent, spec.judge.name), load)
    if judge.agent.spec.backend == sharing.PERSON:
        raise ValueError(f"the judge, {judge.name!r}, is a person; a judge is an agent")
    return (judge,)


def _now() -> datetime:
    return datetime.now(UTC)


def _record(
    spec: MootSpec, turn: int, at: datetime, seat: Seat, span: trace.Span, **rest: object
) -> Record:
    trace_id, span_id = tracing.ids(span)
    return Record(
        moot=spec.name,
        turn=turn,
        at=at.isoformat(timespec="seconds"),
        speaker=seat.name,
        trace_id=trace_id,
        span_id=span_id,
        **rest,  # type: ignore[arg-type]
    )


def _take(
    spec: MootSpec,
    turn: int,
    at: datetime,
    seat: Seat,
    agent: Agent,
    messages: Sequence[Message],
    span: trace.Span,
) -> Record:
    """One turn, taken inside its span: the record of what the agent said, or why not.

    `agent` is the seat's, as briefed for this turn.
    """
    try:
        result = agent.run(messages, seat.participant.tools)
    except Exception as error:  # a participant's failure is a fact of the conversation
        reason = f"{type(error).__name__}: {error}"
        span.record_exception(error)
        span.set_status(Status(StatusCode.ERROR, reason))
        return _record(spec, turn, at, seat, span, text="", ok=False, error=reason)
    # Under the transcript's names for them, so the two read alike.
    if result.model:
        span.set_attribute(FIELD_NAMES["model"], result.model)
    span.set_attribute(FIELD_NAMES["input_tokens"], result.usage.input_tokens)
    span.set_attribute(FIELD_NAMES["output_tokens"], result.usage.output_tokens)
    return _record(
        spec,
        turn,
        at,
        seat,
        span,
        text=result.text,
        actions=tuple(kept(asdict(a), spec.cut_actions_at) for a in result.actions),
        model=result.model,
        input_tokens=result.usage.input_tokens,
        output_tokens=result.usage.output_tokens,
    )


def stands(spec: MootSpec, record: Record, span: trace.Span) -> Record:
    """The record with where its turn stands on the draft, from its text, in a moot with one."""
    if spec.draft is None or not record.ok:
        return record
    agreement, answer = drafting.position(record.text)
    if agreement is None and answer is None:
        return record
    if agreement is not None:
        span.set_attribute("council_of_the_wise.agreement", agreement)
    return replace(record, agreement=agreement, answer=answer)


def briefed_on_draft(spec: MootSpec, agent: Agent, *, blind: bool = False) -> Agent:
    """The agent told the draft and asked where it stands, in a moot with one; a person isn't.

    A blind turn is told there's a draft and asked for its answer, and isn't shown the text.
    """
    if spec.draft is None or spec.shared is None:
        return agent
    return sharing.briefed(agent, drafting.briefing(spec.draft, spec.shared, blind=blind))


def blinding(spec: MootSpec, earlier: Sequence[Record], people: Collection[str]) -> bool:
    """Whether the moot's first round is blind: its file says so, and the moot began blind.

    A moot gone on from its transcript keeps a blind round blind, and doesn't blind a first round
    that was taken in sight of the others: the agents' records say which it was. A person's turn
    is never blind, and one alone says nothing of the round.
    """
    agents = [r for r in earlier if not r.judge and r.speaker not in people]
    return spec.blind_first_round and (not agents or any(r.blind for r in agents))


def spoken(earlier: Sequence[Record]) -> set[str]:
    """The seats that have answered: in a blind round, the ones no longer blind.

    Any turn that didn't fail is an answer, one with no text included: a seat that only acts.
    """
    return {r.speaker for r in earlier if r.ok and not r.judge}


def blind_for(blind_round: bool, seat: Seat, said: set[str]) -> bool:
    """Whether the seat's turn is blind: it's an agent's, and it hasn't said anything yet."""
    return blind_round and seat.name not in said and seat.agent.spec.backend != sharing.PERSON


def _read(
    spec: MootSpec,
    turn: int,
    at: datetime,
    judge: Seat,
    messages: Sequence[Message],
    folder: Path | None,
    last: Mapping[str, tuple[str, int]],
    using: trace.Tracer,
) -> Record | None:
    """The judge's read, as turn `turn`: its line, or its failure; None when it keeps quiet.

    It's told its job, and the shared folder as the seats are. What it changes in the folder is
    its turn's, as a seat's is. A read that keeps quiet is written nowhere, unless it changed the
    folder: then it's a turn with no text and the changes. Its span says it kept quiet.
    """
    said: tracing.TurnAttributes = {
        "council_of_the_wise.turn": turn,
        "council_of_the_wise.speaker": judge.name,
        "council_of_the_wise.judge": True,
    }
    span = tracing.start(using, f"judge {turn}", said)
    with trace.use_span(span, end_on_exit=True):
        agent, before = sharing.briefed(judge.agent, judging.note(spec)), {}
        if folder is not None:
            before = sharing.files_in(folder)
            if folder.is_dir():
                agent = sharing.briefed(agent, sharing.briefing(folder, last))
        try:
            record = replace(_take(spec, turn, at, judge, agent, messages, span), judge=True)
        except StopRequested:
            span.set_attribute("council_of_the_wise.not_taken", True)
            raise
        changed = sharing.changes(before, sharing.files_in(folder)) if folder is not None else ()
        if changed:
            record = replace(record, shared=changed)
            span.set_attribute("council_of_the_wise.shared_changed", [c["file"] for c in changed])
        if record.ok and judging.passes(record.text):
            span.set_attribute("council_of_the_wise.judge.quiet", True)
            if not changed:
                return None
            record = replace(record, text="")
    return record


def _sound(record: Record) -> bool:
    """Whether a record read back has the kinds of values a turn is written with."""
    named = (record.moot, record.speaker, record.text, record.trace_id, record.span_id)
    return (
        isinstance(record.turn, int)
        and not isinstance(record.turn, bool)
        and record.turn > 0
        and isinstance(record.ok, bool)
        and all(isinstance(value, str) for value in named)
    )


def earlier_turns(spec: MootSpec, transcript: Transcript) -> list[Record]:
    """The turns the transcript already holds, read back and checked as this moot's, in order.

    A line that can't be read back as a turn is refused, and so is a transcript of another moot or
    of more than one conversation. A last line cut short (a run killed as it wrote) is refused with
    how to go on: the transcript is what was said, and it isn't edited here.
    """
    path = transcript.path
    if not path.exists():
        return []
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    records: list[Record] = []
    for number, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            record = Record.from_json(line)
        except (ValueError, TypeError, KeyError, AttributeError) as error:
            if number == len(lines) and not line.endswith("\n"):
                raise ValueError(
                    f"{path}'s last line is cut short, a turn being written when a run was"
                    " stopped; remove it to go on from the turns before it"
                ) from error
            raise ValueError(
                f"{path} can't be read back as a transcript: line {number}: {error}"
            ) from error
        if not _sound(record):
            raise ValueError(
                f"{path} can't be read back as a transcript: line {number} isn't a turn as one"
                " is written"
            )
        records.append(record)
    others = sorted({r.moot for r in records} - {spec.name})
    if others:
        raise ValueError(f"{path} is the transcript of moot {others[0]!r}, not {spec.name!r}")
    for before, after in pairwise(records):
        if after.turn <= before.turn:
            raise ValueError(
                f"{path} holds more than one conversation: turn {after.turn} follows turn"
                f" {before.turn}, as runs wrote it before a moot went on from its transcript;"
                " move it to start over"
            )
    return records


def ended(spec: MootSpec, earlier: Sequence[Record], most: int) -> StoppedBy | None:
    """Why a moot with these turns behind it takes no more: its phrase, or its limit; else None."""
    if not earlier:
        return None
    last = earlier[-1]
    if last.ok and not last.judge and roles.closes(spec, last.speaker, last.text):
        return "phrase"
    if last.turn >= most:
        return "turns"
    return None


def out_of_time(spec: MootSpec, began: datetime, now: datetime) -> bool:
    """Whether a run that began at `began` has gone on as long as `stop.minutes` lets it."""
    minutes = spec.stop.minutes
    return minutes is not None and now - began >= timedelta(minutes=minutes)


def _next_seat(spec: MootSpec, seats: Sequence[Seat], earlier: Sequence[Record]) -> int:
    """Where the order goes on: after the last speaker still in the moot, else from the top.

    A moot that stopped at a failed turn gives that turn back to whoever failed it, past any line
    of the judge's after it.
    """
    names = [s.name for s in seats]
    turns = [r for r in earlier if not r.judge]  # the order is the seats'
    if turns and not turns[-1].ok and spec.on_error == "stop" and turns[-1].speaker in names:
        return names.index(turns[-1].speaker)
    for record in reversed(turns):
        if record.speaker in names:
            return (names.index(record.speaker) + 1) % len(names)
    return 0


def run(
    spec: MootSpec,
    transcript: Transcript,
    *,
    load: Loader = load_agent,
    sleep: Sleeper = time.sleep,
    now: Clock = _now,
    watch: Watcher | None = None,
    opened: Callable[[], None] | None = None,
    resumed: Recap | None = None,
    turns: int | None = None,
    pace: float | None = None,
    tracer: trace.Tracer | None = None,
    door: Door | None = None,
    doing: Doing | None = None,
) -> Outcome:
    """Hold the moot: every participant in turn until the stop rule says so.

    A transcript that already holds turns of this moot is gone on from: the conversation is the
    opening and every turn it holds, the turns are numbered on from its last, and the turn limit
    counts them all. The moot's participants are the spec's as it is now, with every seat open, and
    the order goes on after the last speaker who is still in it; one who has left stays in the
    conversation as it was. A moot stopped at a failed turn gives that turn back to whoever failed
    it, and one that ended at its phrase stays ended. A transcript of another moot, one that can't
    be read back or one that can't be written is refused before any turn. The outcome counts the
    whole conversation; the moot's span, this run's turns.

    With a shared folder, each agent is told at the start of its turn where it is and what's in it,
    once it's there, and the turn's record says which of its files changed while the turn was taken
    (`shared`). With a draft, each agent is told its text too, and asked where it stands; what the
    turn says is kept in its record (`agreement`, `answer`): see `draft`. The folder is made before
    the first turn when a pod seat is given it to write in.

    Under `on_error: continue`, a participant whose turns fail `failures_in_a_row` times running
    loses its seat, and the others go on in the same order; with no one left, the moot stops.
    `load` loads each participant's agent: the command's tells a person's seat not to show the
    turns it prints. `sleep` and `now` are swapped in tests. `opened` is called once every seat's
    check has passed, before the first turn, then `resumed` with the turns the transcript already
    held, if it held any, and `watch` with each record as it's written. `turns`
    and `pace` override the spec's. The moot is a span, and each turn a span inside it, made by
    `tracer` (the program's, by default): see `tracing`. `StopRequested`, raised by a participant's
    backend, `watch` or `sleep`, stops the moot there, `stopped_by: request`.

    A president or scribe is told of its job at the start of each of its turns, and with a president
    only its turn ends the moot at the phrase. A judge reads the moot after every `judge.every`
    turns of the seats, and a line it writes is a turn: see `judge`. With `stop.minutes`, no turn
    starts once the run has gone on that long, `stopped_by: time`.

    An open moot (`order: open`) is held by `open_order.converse`: every seat replies at once, a
    person's message comes in through `door`, and `doing` is told what each seat is doing. A
    person can take a seat in one only through a door.
    """
    if spec.order == "open" and spec.judge is not None:  # as the bench may switch it
        raise ValueError(judging.JUDGE_OPEN)
    seats = seats_for(spec, load)
    judge = next(iter(judges(spec, load)), None)
    if spec.order == "open" and door is None:  # before a terminal is asked for
        people = [s.name for s in seats if s.agent.spec.backend == sharing.PERSON]
        if people:
            raise ValueError(
                f"an open moot seats a person only at the bench: {', '.join(people)};"
                " run it with council ui"
            )
    check_seats([*seats, *([judge] if judge is not None else [])])
    earlier = earlier_turns(spec, transcript)
    transcript.ready()
    folder = spec.shared
    if folder is not None and any(_writes_in(seat, folder) for seat in seats):
        folder.mkdir(parents=True, exist_ok=True)  # OSError, before any turn, if it can't be
    last = sharing.last_changed([(r.speaker, r.turn, r.shared) for r in earlier])
    if opened is not None:
        opened()
    if earlier and resumed is not None:
        resumed(earlier)
    most = spec.stop.turns if turns is None else turns
    wait = spec.pace if pace is None else pace
    using = tracing.tracer() if tracer is None else tracer
    began = now()
    messages: list[Message] = [Message(spec.host, spec.opening)]
    messages += [Message(r.speaker, r.text) for r in earlier if r.ok]
    failed_before = sum(1 for r in earlier if not r.ok)
    failed = 0
    stopped_by: StoppedBy = "turns"
    before = earlier[-1].turn if earlier else 0
    taken = before
    seated = list(seats)
    position = _next_seat(spec, seats, earlier)
    in_a_row = dict.fromkeys((s.name for s in seats), 0)
    unseated: list[str] = []
    attributes: tracing.TurnAttributes = {
        "council_of_the_wise.moot": spec.name,
        "council_of_the_wise.order": spec.order,
    }
    links: list[trace.Link] = []
    if earlier:
        attributes["council_of_the_wise.resumed_after"] = before
        links = tracing.link_to(earlier[-1].trace_id, earlier[-1].span_id)
    done = ended(spec, earlier, most)
    if done is not None:
        stopped_by = done
        most = before  # no turns left to take
    moot = tracing.start(using, f"moot {spec.name}", attributes, links)
    with trace.use_span(moot, end_on_exit=True):
        if spec.order == "open" and done is None:
            from .open_order import converse  # it builds on this module

            held = converse(
                spec,
                transcript,
                seats,
                earlier,
                most=most,
                rest=wait,
                now=now,
                watch=watch,
                door=door,
                doing=doing,
                using=using,
                moot=moot,
                last=last,
                began=began,
            )
            taken, failed, stopped_by, unseated = (
                held.turns,
                held.failed,
                held.stopped_by,
                held.unseated,
            )
        so_far = list(earlier)  # the turns so far, for when the judge reads
        persons = {s.name for s in seats if s.agent.spec.backend == sharing.PERSON}
        blind_round, said_so_far = blinding(spec, earlier, persons), spoken(earlier)
        turn = before + 1 if spec.order == "round-robin" else most + 1
        while turn <= most:
            if out_of_time(spec, began, now()):
                stopped_by = "time"
                break
            if judge is not None and turn < most and judging.due(spec.judge, so_far):
                try:
                    read = _read(spec, turn, now(), judge, messages, folder, last, using)
                except StopRequested:
                    stopped_by = "request"
                    break
                if read is None:  # a pass goes on to the seat, if there's still time
                    if out_of_time(spec, began, now()):
                        stopped_by = "time"
                        break
                else:  # a line, a failed read, or a pass that changed the folder
                    if read.ok and read.text:
                        messages.append(Message(judge.name, read.text))
                    elif not read.ok:
                        failed += 1
                    if read.shared:
                        last = sharing.last_changed([(judge.name, turn, read.shared)], last)
                    transcript.append(read)
                    so_far.append(read)
                    taken = turn
                    turn += 1
                    try:
                        if watch is not None:
                            watch(read)
                        if wait > 0:  # a seat's turn is left: the judge reads only then
                            sleep(wait)
                    except StopRequested:
                        stopped_by = "request"
                        break
                    continue
            seat = seated[position]
            at = now()
            said: tracing.TurnAttributes = {
                "council_of_the_wise.turn": turn,
                "council_of_the_wise.speaker": seat.name,
            }
            span = tracing.start(using, f"turn {turn}", said)
            with trace.use_span(span, end_on_exit=True):
                agent, before_turn = seat.agent, {}
                job = roles.note(spec, seat.name)
                if job is not None:
                    agent = sharing.briefed(agent, job)
                if folder is not None:
                    before_turn = sharing.files_in(folder)
                    if folder.is_dir():  # one that isn't there yet is nothing to tell of
                        agent = sharing.briefed(agent, sharing.briefing(folder, last))
                blind = blind_for(blind_round, seat, said_so_far)
                agent = briefed_on_draft(spec, agent, blind=blind)
                try:  # a blind turn is on the opening alone
                    seen = messages[:1] if blind else messages
                    record = _take(spec, turn, at, seat, agent, seen, span)
                except StopRequested:
                    span.set_attribute("council_of_the_wise.not_taken", True)
                    stopped_by = "request"
                    break
                record = stands(spec, record, span)
                if blind:
                    record = replace(record, blind=True)
                    span.set_attribute("council_of_the_wise.blind", True)
                if folder is not None:
                    changed = sharing.changes(before_turn, sharing.files_in(folder))
                    if changed:
                        record = replace(record, shared=changed)
                        span.set_attribute(
                            "council_of_the_wise.shared_changed", [c["file"] for c in changed]
                        )
                        last = sharing.last_changed([(seat.name, turn, changed)], last)
                in_a_row[seat.name] = 0 if record.ok else in_a_row[seat.name] + 1
                cap = spec.failures_in_a_row
                if spec.on_error == "continue" and not record.ok and in_a_row[seat.name] >= cap:
                    record = replace(record, unseated=True)
                    span.set_attribute("council_of_the_wise.unseated", True)
            if record.ok:
                messages.append(Message(seat.name, record.text))
                said_so_far.add(seat.name)
            else:
                failed += 1
            transcript.append(record)
            so_far.append(record)
            taken = turn
            requested = False
            if watch is not None:
                try:
                    watch(record)
                except StopRequested:  # the turn is written: its own consequences come first
                    requested = True
            if not record.ok and spec.on_error == "stop":
                stopped_by = "error"
                break
            if record.unseated:
                seated.pop(position)
                unseated.append(seat.name)
                if not seated:
                    stopped_by = "failures"
                    break
            else:
                position += 1
            position %= len(seated)
            if record.ok and roles.closes(spec, seat.name, record.text):
                stopped_by = "phrase"
                break
            if turn < most:
                try:
                    if wait > 0 and not requested:
                        sleep(wait)
                except StopRequested:
                    requested = True
                if requested:
                    stopped_by = "request"
                    break
            turn += 1
        moot.set_attribute(
            "council_of_the_wise.turns", taken - before
        )  # this run's: its trace's own
        moot.set_attribute("council_of_the_wise.failed", failed)
        moot.set_attribute("council_of_the_wise.stopped_by", stopped_by)
        if unseated:
            moot.set_attribute("council_of_the_wise.unseated", unseated)
        if stopped_by == "error":
            moot.set_status(Status(StatusCode.ERROR, "stopped at a failed turn"))
        elif stopped_by == "failures":
            moot.set_status(Status(StatusCode.ERROR, "stopped with every seat lost"))
    trace_id, _ = tracing.ids(moot)
    return Outcome(
        turns=taken,
        failed=failed_before + failed,
        stopped_by=stopped_by,
        trace_id=trace_id,
        unseated=tuple(unseated),
        resumed_after=before,
    )


def _writes_in(seat: Seat, folder: Path) -> bool:
    """Whether the seat was given the folder to write in."""
    env = seat.agent.spec.options.get("env") or {}
    if not isinstance(env, Mapping):
        return False
    return str(folder) in str(env.get(sharing.WRITE_FOLDERS, "")).split(os.pathsep)


def check_seats(seats: Sequence[Seat]) -> None:
    """Ask each seat's backend whether it can run the seat's agent; raise naming every refusal.

    It's the backend the seat will run on, whatever loaded it, given the tools the moot grants the
    seat. A check refuses what the backend's run would with them: a pod that isn't there, a Claude
    Code that can't be found, an MCP server that clashes with one of the agent's own. A tool the
    backend can't offer passes, and is left out at the turn as it would be here: a pod brings its
    own, and Claude Code takes MCP servers only.
    """
    refused = []
    for seat in seats:
        check = getattr(seat.agent.backend, "check", None)
        if not callable(check):
            continue
        try:
            check(seat.agent.spec, seat.participant.tools)
        except (SpecError, BackendUnavailable) as error:
            said = str(error)
        except Exception as error:  # a plugin's, so anything it raises is its refusal
            said = f"{type(error).__name__}: {error}"
        else:
            continue
        refused.append(said if said.startswith(f"{seat.name}:") else f"{seat.name}: {said}")
    if refused:
        count = f"{len(refused)} participant{'s' if len(refused) > 1 else ''}"
        raise MootCannotRunError("\n".join([f"{count} can't run:", *refused]))


def participants_of(spec: MootSpec, load: Loader = load_agent) -> Sequence[str]:
    """The participants' names, with their agents and the judge's loaded and every check passed."""
    seats = seats_for(spec, load)
    check_seats([*seats, *judges(spec, load)])
    return [s.name for s in seats]
