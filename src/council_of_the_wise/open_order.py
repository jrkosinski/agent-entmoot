"""The open order: every seat replies at once, and each reply goes in as soon as it's done.

The conversation starts at the opening, which every seat replies to. A seat that has posted, or
kept quiet, waits until someone else posts, then reads the whole conversation and replies again; a
waiting seat makes no call. Each seat's calls run in a thread of their own, and the turns are
numbered in the order they go in.

A reply can cross others. When one is ready and someone else has posted since its writer last read,
the writer gets a second look: what came in, and its reply, to post as it is, rewrite, or drop as
said already. It's looked at again while more comes in, up to `MOST_LOOKS`, then posted as it
stands. Each turn keeps how far its writer had read (`read`). A call in progress isn't cut short:
that would spend the work and could keep a slow seat from ever posting.

A reply of `QUIET` (or nothing) keeps the seat quiet, and isn't written unless the shared folder
changed since the turn before: then it's a turn with no text and the changes. A failed call is
tried again after the seat's rest, or `RETRY_AFTER` when that's longer. A person's message comes
in through a `Door`, as soon as it's sent. Without a person, a conversation in which every seat
keeps quiet has nothing more coming, and ends, `stopped_by: quiet`.

With seats writing at once, who changed a file in the shared folder can't be told. A turn's
`shared` says what changed there since the turn before it, whoever changed it.

Once the moot is ending (its turns, its phrase, its minutes, a failure under `on_error: stop`, every
seat lost, or Stop), no call starts, and the replies in progress are waited for and dropped. Every
thread checks for Stop and the time limit before it posts, and a rest is cut short.
"""

from __future__ import annotations

import queue
import re
import threading
import time
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from agent_commons import Agent, Message, Turn
from opentelemetry import context as otel_context
from opentelemetry import trace
from opentelemetry.trace import Status, StatusCode

from . import roles, tracing
from . import shared as sharing
from .draft import is_tag
from .moot import (
    Clock,
    Doing,
    Seat,
    StoppedBy,
    StopRequested,
    Watcher,
    _record,
    blind_for,
    blinding,
    briefed_on_draft,
    out_of_time,
    spoken,
    stands,
)
from .spec import MootSpec
from .transcript import FIELD_NAMES, Record, Transcript, kept

QUIET = "PASS"
QUIET_MARKS = "*_.!,;:`'\"\u201c\u201d\u2018\u2019 "  # what a model may put around the word
TRAILER = re.compile(r"\[[^\[\]\n]*\]")  # a line a backend puts after the reply: a pod's cost
MOST_LOOKS = 2  # second looks at one reply before it goes in as it stands
TICK = 0.2  # seconds the moot's own thread waits for a person's message before it looks around
RETRY_AFTER = 10.0  # seconds at least before a failed call is tried again: a pod may be starting

Settled = Literal["posted", "quiet", "failed", "dropped"]  # how a seat's reply came out

OPEN_NOTE = (
    "This conversation is open: there are no turns. Everyone reads the whole conversation and"
    " replies at once, and each reply goes in as soon as it's written, which means others may post"
    " while you write. Post when you have something to add, and keep it short. To keep quiet,"
    f" reply with the single word {QUIET}."
)


def second_look(came: int, draft: str) -> str:
    """What a seat is told when others posted while it wrote its reply."""
    what = "a message" if came == 1 else f"{came} messages"
    return (
        f"While you wrote the reply below, {what} came in: the last in the conversation. Read"
        " them, then give what you'll post now: your reply as it is, a rewrite of it, or"
        f" {QUIET} if what you meant to say has been said.\n\nYour reply:\n\n{draft}"
    )


def keeps_quiet(text: str) -> bool:
    """Whether a reply keeps its seat quiet: nothing, or the quiet word alone.

    A bracketed line after it, which a pod adds with its cost, doesn't count, and nor do the draft's
    tag lines after the quiet word, which a seat asked for them may add out of habit. The tag lines
    alone are a position, said: not quiet.
    """
    said_lines = [line.strip() for line in text.splitlines() if line.strip()]
    lines = [line for line in said_lines if not is_tag(line)]
    if said_lines and not lines:
        return False
    while len(lines) > 1 and TRAILER.fullmatch(lines[-1]):
        lines.pop()
    said = " ".join(lines).strip(QUIET_MARKS).strip()
    return not said or said.upper() == QUIET


class Door:
    """Where a person's message comes into an open moot, the moment it's sent, and Stop knocks."""

    def __init__(self) -> None:
        self._inbox: queue.SimpleQueue[tuple[str, str]] = queue.SimpleQueue()
        self._stopped = threading.Event()
        self._finishing = threading.Event()
        self._lock = threading.Lock()
        self._back: list[tuple[str, str]] = []  # taken and handed back: they come out first
        self._gone: set[str] = set()

    def send(self, name: str, text: str) -> None:
        """A person's message, to go in next."""
        self._inbox.put((name, text))

    def hand_back(self, item: tuple[str, str]) -> None:
        """A message taken that didn't go in, ahead of the ones sent after it."""
        with self._lock:
            self._back.append(item)

    def leave(self, name: str) -> None:
        """A person leaves: the moot no longer waits on them to say anything."""
        with self._lock:
            self._gone.add(name)

    @property
    def gone(self) -> frozenset[str]:
        """Who has left."""
        with self._lock:
            return frozenset(self._gone)

    def stop(self) -> None:
        """Ask the moot to stop: no call starts after this."""
        self._stopped.set()

    @property
    def stopped(self) -> bool:
        """Whether Stop has knocked."""
        return self._stopped.is_set()

    def finish(self) -> None:
        """Ask the moot to end once the replies being written are posted: no new one starts.

        How the bench switches an open moot to round-robin. A reply being written goes in as it
        stands, with no second look; a message sent meanwhile is kept, and Stop still drops.
        """
        self._finishing.set()

    @property
    def finishing(self) -> bool:
        """Whether the moot has been asked to finish."""
        return self._finishing.is_set()

    def take(self, timeout: float) -> tuple[str, str] | None:
        """The next message, waiting up to `timeout` for one; None when none came."""
        with self._lock:
            if self._back:
                return self._back.pop(0)
        try:
            return self._inbox.get(timeout=timeout)
        except queue.Empty:
            return None

    def left(self) -> list[tuple[str, str]]:
        """The messages that didn't go in before the moot ended, taken out."""
        out = []
        while (item := self.take(0)) is not None:
            out.append(item)
        return out


@dataclass(frozen=True)
class Held:
    """How an open moot ended: its last turn, this run's failures, why, and who lost a seat."""

    turns: int
    failed: int
    stopped_by: StoppedBy
    unseated: list[str]


@dataclass
class _Chair:
    """A seat taking part, and how far it has read."""

    seat: Seat
    read: int  # how many of the room's messages it has read
    waiting: bool = False
    gone: bool = False
    in_a_row: int = 0


@dataclass
class _Draft:
    """A reply being written: its calls' text, actions and tokens so far."""

    text: str = ""
    model: str | None = None
    actions: list[dict[str, Any]] = field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0

    def add(self, turn: Turn, cut_at: int) -> None:
        self.text = turn.text
        self.model = turn.model or self.model
        self.actions += [kept(asdict(a), cut_at) for a in turn.actions]
        self.input_tokens += turn.usage.input_tokens
        self.output_tokens += turn.usage.output_tokens


class _Room:
    """The conversation as it stands, guarded by one condition, and the seats' threads in it."""

    def __init__(
        self,
        spec: MootSpec,
        transcript: Transcript,
        seats: Sequence[Seat],
        earlier: Sequence[Record],
        **given: Any,
    ) -> None:
        self.spec = spec
        self.transcript = transcript
        self.most: int = given["most"]
        self.rest: float = given["rest"]
        self.now: Clock = given["now"]
        self.watch: Watcher | None = given["watch"]
        self.door: Door | None = given["door"]
        self.doing: Doing | None = given["doing"]
        self.using: trace.Tracer = given["using"]
        self.moot: trace.Span = given["moot"]
        self.last: dict[str, tuple[str, int]] = dict(given["last"])
        self.began: datetime = given["began"]
        self.folder: Path | None = spec.shared
        self.lock = threading.Condition()
        self.messages = [Message(spec.host, spec.opening)]
        self.turn_of = [0]  # each message's turn; the opening's is 0
        for record in earlier:
            if record.ok and record.text:
                self.messages.append(Message(record.speaker, record.text))
                self.turn_of.append(record.turn)
        self.turn = earlier[-1].turn if earlier else 0
        self.ending: StoppedBy | None = None
        self.failed = 0
        self.unseated: list[str] = []
        self.crash: BaseException | None = None
        self.claimed = sharing.files_in(self.folder) if self.folder is not None else {}
        self.people = {s.name for s in seats if s.agent.spec.backend == sharing.PERSON}
        self.seats = {s.name: s for s in seats}
        last: dict[str, Record] = {r.speaker: r for r in earlier if not r.judge}
        self.wrote_blind = {name for name, record in last.items() if record.blind}
        self.chairs = [_Chair(s, self._read_by(s.name)) for s in seats if s.name not in self.people]
        self.blind_round = blinding(spec, earlier, self.people)
        self.said = spoken(earlier)  # in a blind round, the seats no longer blind

    def _read_by(self, name: str) -> int:
        """How much a seat going on from the transcript has read: up to its own last message.

        One whose last message was blind read the opening alone.
        """
        if name in self.wrote_blind:
            return 1
        for index in range(len(self.messages) - 1, -1, -1):
            if self.messages[index].speaker == name:
                return index + 1
        return 0

    # Under the lock

    def _stopping(self) -> bool:
        """Whether the moot is ending, ended here if Stop has knocked or its time is up.

        Every thread asks before it posts or starts a call, which means a reply done just after
        either is dropped.
        """
        if self.ending is None and self.door is not None and self.door.stopped:
            self._end("request")
        elif self.ending is None and out_of_time(self.spec, self.began, self.now()):
            self._end("time")
        return self.ending is not None

    def _finishing(self) -> bool:
        """Whether the moot is to end once the replies being written are posted."""
        return self.door is not None and self.door.finishing

    def _due(self, chair: _Chair) -> bool:
        name = chair.seat.name
        return any(m.speaker != name for m in self.messages[chair.read :])

    def _end(self, why: StoppedBy) -> None:
        if self.ending is None:
            self.ending = why
        self.lock.notify_all()

    def _tell(self, name: str, what: str) -> None:
        if self.doing is not None:
            self.doing(name, what)

    def _folder_changed(self) -> bool:
        """Whether the shared folder changed since the turn before."""
        return self.folder is not None and sharing.files_in(self.folder) != self.claimed

    def _changed(self) -> tuple[sharing.Change, ...]:
        """The shared folder's changes since the turn before."""
        if self.folder is None:
            return ()
        now = sharing.files_in(self.folder)
        changed = sharing.changes(self.claimed, now)
        self.claimed = now
        return changed

    def _post(self, chair: _Chair | None, seat: Seat, span: trace.Span, **fields: Any) -> Record:
        """Write a turn, and see to what it ends; the caller holds the lock and the turn's span."""
        turn = self.turn + 1
        record = _record(self.spec, turn, self.now(), seat, span, shared=self._changed(), **fields)
        record = stands(self.spec, record, span)
        span.update_name(f"turn {turn}")
        span.set_attribute("council_of_the_wise.turn", turn)
        if record.blind:
            span.set_attribute("council_of_the_wise.blind", True)
        if chair is not None:
            chair.in_a_row = 0 if record.ok else chair.in_a_row + 1
            cap = self.spec.failures_in_a_row
            if self.spec.on_error == "continue" and not record.ok and chair.in_a_row >= cap:
                record = replace(record, unseated=True)
                span.set_attribute("council_of_the_wise.unseated", True)
                chair.gone = True
                self.unseated.append(seat.name)
        if record.shared:
            span.set_attribute(
                "council_of_the_wise.shared_changed", [c["file"] for c in record.shared]
            )
            self.last = sharing.last_changed([(seat.name, turn, record.shared)], self.last)
        self.transcript.append(record)
        self.turn = turn
        if record.ok:
            self.said.add(seat.name)
        if record.ok and record.text:
            self.messages.append(Message(seat.name, record.text))
            self.turn_of.append(turn)
        if not record.ok:
            self.failed += 1
        self.lock.notify_all()
        requested = False
        if self.watch is not None:
            try:
                self.watch(record)
            except StopRequested:  # the turn is written: its own consequences come first
                requested = True
        if not record.ok and self.spec.on_error == "stop":
            self._end("error")
        elif self.chairs and all(c.gone for c in self.chairs):
            self._end("failures")
        elif record.ok and roles.closes(self.spec, seat.name, record.text):
            self._end("phrase")
        elif turn >= self.most:
            self._end("turns")
        if requested:
            self._end("request")
        return record

    # A seat's thread

    def sit(self, chair: _Chair, context: otel_context.Context) -> None:
        """Reply whenever there's something new, until the moot ends or the seat is lost."""
        token = otel_context.attach(context)
        try:
            while True:
                with self.lock:
                    chair.waiting = True
                    self.lock.notify_all()
                    while self.ending is None and (self._finishing() or not self._due(chair)):
                        self.lock.wait()
                    chair.waiting = False
                    if self._stopping():
                        return
                    blind = blind_for(self.blind_round, chair.seat, self.said)
                    seen = list(self.messages)[: 1 if blind else None]
                    turns = list(self.turn_of)[: 1 if blind else None]
                came_of_it = self._reply(chair, seen, turns, blind=blind)
                if chair.gone or self.ending is not None:
                    return
                if came_of_it == "failed":
                    self._rest(max(self.rest, RETRY_AFTER))
                elif came_of_it == "posted":
                    self._rest(self.rest)
        except StopRequested:
            with self.lock:
                self._end("request")
        except BaseException as error:  # a fault here, not the seat's: the moot's to raise
            with self.lock:
                self.crash = self.crash or error
                self._end("error")
        finally:
            with self.lock:
                chair.waiting = False
                chair.gone = chair.gone or self.ending is None
                self.lock.notify_all()
            otel_context.detach(token)

    def _rest(self, seconds: float) -> None:
        """Wait `seconds`, or until the moot ends."""
        end = time.monotonic() + seconds
        with self.lock:
            while (
                not self._stopping()
                and not self._finishing()
                and (left := end - time.monotonic()) > 0
            ):
                self.lock.wait(min(left, TICK))

    def _agent(self, seat: Seat, *more: str, blind: bool = False) -> Agent:
        agent = seat.agent
        job = roles.note(self.spec, seat.name)
        for said in [*([job] if job else []), OPEN_NOTE, *more]:
            agent = sharing.briefed(agent, said)
        if self.folder is not None and self.folder.is_dir():
            briefing = sharing.briefing(self.folder, self.last, who=False)
            agent = sharing.briefed(agent, briefing)
        return briefed_on_draft(self.spec, agent, blind=blind)

    def _call(
        self, seat: Seat, messages: Sequence[Message], *more: str, blind: bool = False
    ) -> Turn:
        return self._agent(seat, *more, blind=blind).run(messages, seat.participant.tools)

    def _reply(
        self, chair: _Chair, seen: list[Message], turns: list[int], *, blind: bool = False
    ) -> Settled:
        """Write a reply to what the seat has seen, look again while others post, and settle it.

        A blind reply is written on the opening alone and posted as it stands, with no second look.
        """
        seat = chair.seat
        name = seat.name
        span = tracing.start(self.using, "reply", {"council_of_the_wise.speaker": name})
        with trace.use_span(span, end_on_exit=True):
            draft = _Draft()
            self._tell_unlocked(name, "writing")
            try:
                draft.add(self._call(seat, seen, blind=blind), self.spec.cut_actions_at)
            except StopRequested:  # the reply goes unwritten: the page stops waiting for it
                self._tell_unlocked(name, "dropped")
                raise
            except Exception as error:  # a participant's failure is a fact of the conversation
                reason = f"{type(error).__name__}: {error}"
                span.record_exception(error)
                span.set_status(Status(StatusCode.ERROR, reason))
                with self.lock:  # unread still: it tries again after a while
                    if self._stopping():
                        return self._dropped(name, span)
                    self._post(
                        chair,
                        seat,
                        span,
                        text="",
                        ok=False,
                        error=reason,
                        read=turns[-1],
                        blind=blind,
                    )
                return "failed"
            looks = 0
            while True:
                with self.lock:
                    if self._stopping():
                        return self._dropped(name, span)
                    came = [m for m in self.messages[len(seen) :] if m.speaker != name]
                    finished = not came or looks >= MOST_LOOKS or keeps_quiet(draft.text) or blind
                    if finished or self._finishing():  # finishing: as it stands
                        return self._settle(chair, span, draft, seen, turns, blind=blind)
                    now_seen, now_turns = list(self.messages), list(self.turn_of)
                looks += 1
                span.set_attribute("council_of_the_wise.looks", looks)
                self._tell_unlocked(name, "looking again")
                try:
                    draft.add(
                        self._call(seat, now_seen, second_look(len(came), draft.text)),
                        self.spec.cut_actions_at,
                    )
                    seen, turns = now_seen, now_turns  # what the reply was written on, now
                except StopRequested:
                    self._tell_unlocked(name, "dropped")
                    raise
                except Exception as error:  # the reply it had stands
                    span.add_event(
                        "council_of_the_wise.second_look_failed",
                        {"exception.message": f"{type(error).__name__}: {error}"},
                    )
                    looks = MOST_LOOKS

    def _tell_unlocked(self, name: str, what: str) -> None:
        with self.lock:
            self._tell(name, what)

    def _dropped(self, name: str, span: trace.Span) -> Settled:
        span.update_name("dropped")
        span.set_attribute("council_of_the_wise.dropped", True)
        self._tell(name, "dropped")
        return "dropped"

    def _settle(
        self,
        chair: _Chair,
        span: trace.Span,
        draft: _Draft,
        seen: list[Message],
        turns: list[int],
        *,
        blind: bool = False,
    ) -> Settled:
        """Post the reply, or keep quiet; the caller holds the lock."""
        name = chair.seat.name
        chair.read = len(seen)
        quiet = keeps_quiet(draft.text)
        if quiet and blind:  # its answer to the opening: from now on it sees the others
            self.said.add(name)
        if quiet:
            self._tell(name, "quiet")
            if not self._folder_changed():
                span.update_name("quiet")
                span.set_attribute("council_of_the_wise.quiet", True)
                return "quiet"
        if draft.model:
            span.set_attribute(FIELD_NAMES["model"], draft.model)
        span.set_attribute(FIELD_NAMES["input_tokens"], draft.input_tokens)
        span.set_attribute(FIELD_NAMES["output_tokens"], draft.output_tokens)
        self._post(
            chair,
            chair.seat,
            span,
            text="" if quiet else draft.text,
            actions=tuple(draft.actions),
            model=draft.model,
            input_tokens=draft.input_tokens,
            output_tokens=draft.output_tokens,
            read=turns[-1],
            blind=blind,
        )
        return "posted"

    # The moot's own thread

    def _quiet(self) -> bool:
        """Whether nothing more can come: every seat left waits, with nothing new, and no person."""
        if self.door is not None and self.people - self.door.gone:
            return False
        live = [c for c in self.chairs if not c.gone]
        return bool(live) and all(c.waiting and not self._due(c) for c in live)

    def _person(self, name: str, text: str) -> None:
        """A person's message, in as the next turn; the caller holds the lock."""
        seat = self.seats.get(name)
        if seat is None or name not in self.people or not text.strip():
            return
        span = tracing.start(self.using, "turn", {"council_of_the_wise.speaker": name})
        with trace.use_span(span, end_on_exit=True):
            self._post(None, seat, span, text=text, model=sharing.PERSON)

    def hold(self) -> Held:
        """Start every seat's thread, let people in, and see the moot to its end."""
        context = trace.set_span_in_context(self.moot)
        threads = [
            threading.Thread(
                target=self.sit, args=(c, context), name=f"seat {c.seat.name}", daemon=True
            )
            for c in self.chairs
        ]
        with self.lock:
            if self.turn >= self.most:
                self._end("turns")
            elif not self.chairs and not self.people:
                self._end("failures")
        for thread in threads:
            thread.start()
        try:
            while True:
                with self.lock:
                    if self._over():
                        break
                    if (
                        self.door is None or self._finishing()
                    ):  # finishing: messages are the bench's
                        self.lock.wait(TICK)
                        continue
                if self.door is not None and (sent := self.door.take(TICK)) is not None:
                    with self.lock:
                        if not self._stopping() and not self._finishing():
                            self._person(*sent)
                        else:
                            self.door.hand_back(sent)  # for the bench to keep
        finally:
            with self.lock:
                self._end("request")  # unless it's ending already, for its own reason
            for thread in threads:
                thread.join()
            unwritten = self._changed()  # a dropped reply's, say: the moot's span names them
            if unwritten:
                self.moot.add_event(
                    "council_of_the_wise.shared_unwritten",
                    {"council_of_the_wise.shared_changed": [c["file"] for c in unwritten]},
                )
        if self.crash is not None:
            raise self.crash
        return Held(self.turn, self.failed, self.ending or "request", self.unseated)

    def _over(self) -> bool:
        """Whether the moot is ending: finished, quiet, stopped or out of time, ended here if so."""
        if self.ending is None and self._finishing():
            if all(c.waiting or c.gone for c in self.chairs):  # every reply in progress is in
                self._end("request")
        elif self.ending is None and self._quiet():
            self._end("quiet")
        return self._stopping()


def converse(
    spec: MootSpec,
    transcript: Transcript,
    seats: Sequence[Seat],
    earlier: Sequence[Record],
    *,
    most: int,
    rest: float,
    now: Clock,
    watch: Watcher | None,
    door: Door | None,
    doing: Doing | None,
    using: trace.Tracer,
    moot: trace.Span,
    last: dict[str, tuple[str, int]],
    began: datetime,
) -> Held:
    """Hold an open moot from where its transcript leaves off, inside the moot's span.

    `began` is when the run began, which `stop.minutes` counts from. `rest` is how long a seat
    waits after it posts before it reads again. `doing` is told what each seat is doing: writing,
    looking again, quiet or dropped.
    """
    room = _Room(
        spec,
        transcript,
        seats,
        earlier,
        most=most,
        rest=rest,
        now=now,
        watch=watch,
        door=door,
        doing=doing,
        using=using,
        moot=moot,
        last=last,
        began=began,
    )
    return room.hold()


__all__ = ["MOST_LOOKS", "OPEN_NOTE", "QUIET", "Door", "Held", "converse", "keeps_quiet"]
