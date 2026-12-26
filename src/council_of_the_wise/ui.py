"""The bench: a page on this machine that runs a moot, shows its turns and seats a person.

`council ui` serves it. The page picks a moot file (or a transcript, to read), sets its turns
and pace, starts and stops it, and shows each turn as it arrives. A person's seat (an agent on the
`human` backend) is taken at the page: the person can send at any time. What they send between their
turns is queued, and posted as one message when their turn comes. With nothing queued they're asked,
and their `options.wait` is how long they have to send, shown as a countdown. A turn not sent in
time passes, and the page keeps what was typed. Leave does what Ctrl-D does at the
terminal: that turn fails, and so does every later one of theirs in the run.

In an open moot (`order: open`) there are no turns to wait for: what a person sends goes in as soon
as it's sent, and the page shows which seats are writing. What they send before it starts goes in
when it does. Stop takes effect once the replies in progress are done, and they're dropped.

With the page's Wait Out Usage Limits box ticked, an agent's turn that fails on Claude's usage limit
isn't written. The bench waits until the reset time the limit gives, or an hour when it gives none
or gives one already past, and tries the same turn again. Stop ends the wait, and the turn is theirs
again when the moot goes on; unticking the box ends it too, and the turn fails as it would have.

The page shows the moot's shared folder: its files, and each turn's changes to them. A file is
read through the bench, only from inside the folder and only as text, and the page renders
Markdown and Mermaid diagrams with scripts it fetches when a file is first opened.

The server listens on 127.0.0.1 only. Every call needs the token printed when it starts, and a Host
of 127.0.0.1 or localhost, since a page from anywhere else could otherwise start a moot and spend
its participants' usage. It runs one moot at a time; Stop takes effect once the turn in progress is
written, or at once while a person is being asked, whose turn is then theirs again when the moot
goes on.
"""

from __future__ import annotations

import contextlib
import hmac
import json
import re
import secrets
import sys
import threading
import time
import webbrowser
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from agent_commons import Agent, AgentSpec, Capability, Message, SpecError, Turn, agent_from
from agent_commons import load as load_agent
from agent_commons.registry import Backend, TurnFailed
from opentelemetry import context as otel_context
from opentelemetry import trace

from . import avatars
from .cli import CANNOT_RUN, _going_on, _summary, _writable
from .moot import Seat, StopRequested, check_seats, earlier_turns, judges, run, seats_for
from .open_order import Door
from .shared import files_in
from .spec import JUDGE_OPEN, ORDERS, MootSpec, Order, read_moot
from .tracing import exporting, started_in
from .transcript import Record, Transcript

Event = dict[str, Any]

PERSON = "human"
PERSON_OPTIONS = frozenset({"show", "wait"})
MAX_WAIT = 86_400  # seconds, as the terminal's: a day
LARGEST_SHARED = 1_000_000  # bytes of a shared file the page is sent: a plan, not a dump
KEEP_ALIVE = 15  # seconds between the event stream's comments when nothing happens
TOKEN_HEADER = "X-Council-Token"
RETRY_EVERY = 3600  # seconds between tries at a usage limit that gives no reset time
RESET_MARGIN = 60  # seconds after a limit's reset time before its turn is tried again
JUST_PAST = timedelta(hours=12)  # a reset time this recent is read as past, not as the next one
LONGEST_NAP = 60  # seconds: a wait is checked against the clock this often, to outlast a suspend

_LIMIT = re.compile(r"hit your [\w -]*limit|out of usage credits|usage limit", re.IGNORECASE)
_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
_RESET = re.compile(
    r"resets\s+(?:at\s+)?"
    r"(?:(?P<weekday>mon|tue|wed|thu|fri|sat|sun)[a-z]*,?\s+)?"
    r"(?:(?P<month>jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+(?P<day>\d{1,2}),?"
    r"\s+(?:at\s+)?)?"
    r"(?P<hour>\d{1,2})(?::(?P<minute>\d{2}))?\s*(?P<half>am|pm)\b"
    r"(?:\s*\((?P<zone>[^)]+)\))?",
    re.IGNORECASE,
)


def _now() -> datetime:
    return datetime.now(UTC)


def hit_limit(said: str) -> bool:
    """Whether a turn's failure is Claude's usage limit, by the words Claude Code uses for it."""
    return _LIMIT.search(said) is not None


def reset_of(said: str, now: datetime) -> datetime | None:
    """When the usage limit told in `said` resets, read from it; None when it doesn't say.

    Claude Code tells it as `resets 11:20pm (Asia/Bangkok)`, with a date or a weekday before the
    time when it's further off. The zone is the one named, else this machine's. A time with no date
    is the next one after `now`, unless it's past by less than `JUST_PAST`: then it's that one, a
    limit that outlived the time it gave.
    """
    found = _RESET.search(said)
    if found is None:
        return None
    hour, minute = int(found["hour"]), int(found["minute"] or 0)
    if not 1 <= hour <= 12 or minute > 59:
        return None
    hour = hour % 12 + (12 if found["half"].lower() == "pm" else 0)
    zone = now.astimezone().tzinfo
    if found["zone"]:
        with contextlib.suppress(ZoneInfoNotFoundError, ValueError):
            zone = ZoneInfo(found["zone"].strip())
    here = now.astimezone(zone)
    try:
        if found["month"]:
            month = _MONTHS.index(found["month"].lower()) + 1
            when = here.replace(
                month=month,
                day=int(found["day"]),
                hour=hour,
                minute=minute,
                second=0,
                microsecond=0,
            )
            if when <= here - JUST_PAST:
                when = when.replace(year=when.year + 1)
            return when
    except ValueError:  # a day the month hasn't got
        return None
    when = here.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if when <= here - JUST_PAST:
        when += timedelta(days=1)
    if found["weekday"]:
        weekday = _DAYS.index(found["weekday"].lower())
        while when.weekday() != weekday:
            when += timedelta(days=1)
    return when


def _wait_of(spec: AgentSpec) -> int | float | None:
    """A person's wait, checked as the terminal's backend checks it; None when they have none."""
    unknown = sorted(set(spec.options) - PERSON_OPTIONS)
    if unknown:
        raise SpecError(
            f"{spec.name}: unknown option {unknown[0]!r}; a person takes only 'show' and 'wait'"
        )
    if not isinstance(spec.options.get("show", True), bool):
        raise SpecError(f"{spec.name}: 'options.show' is true or false")
    if "wait" not in spec.options:
        return None
    wait = spec.options["wait"]
    if isinstance(wait, bool) or not isinstance(wait, int | float) or not 0 < wait <= MAX_WAIT:
        raise SpecError(
            f"{spec.name}: 'options.wait' is a number of seconds above zero, up to {MAX_WAIT}"
        )
    return wait


def _plain(record: Record) -> Event:
    """A turn as the page gets it: the record's own field names."""
    data = asdict(record)
    data["actions"] = list(data["actions"])
    data["shared"] = list(data["shared"])
    return data


class _Rounds:
    """The round each turn falls in, counted from who has spoken.

    A seat that speaks again starts the next round, unless it's taking back the turn it just failed,
    as a moot stopped on a failed turn gives it back. Seats that come and go change a round's length
    with them. The judge's turns fall in the round the moot is in, and start none: its name is given
    when the moot is known, and learned from its turns when only a transcript is.
    """

    def __init__(self, judges: Iterable[str] = ()) -> None:
        self.round = 1
        self._spoken: set[str] = set()
        self._last: Record | None = None
        self._judges = set(judges)

    def _starts(self, speaker: str) -> bool:
        if speaker in self._judges:
            return False
        taken_back = self._last is not None and self._last.speaker == speaker and not self._last.ok
        return speaker in self._spoken and not taken_back

    def of(self, speaker: str) -> int:
        """The round `speaker`'s next turn falls in."""
        return self.round + 1 if self._starts(speaker) else self.round

    def add(self, record: Record) -> int:
        """Count the turn, and say its round."""
        if record.judge:
            self._judges.add(record.speaker)
            return self.round
        if self._starts(record.speaker):
            self.round += 1
            self._spoken = set()
        self._spoken.add(record.speaker)
        self._last = record
        return self.round


def _judge_named(spec: MootSpec) -> tuple[str, ...]:
    """The judge's name, when the moot has one."""
    return () if spec.judge is None else (spec.judge.name,)


def _numbered(records: Iterable[Record], rounds: _Rounds | None = None) -> list[Event]:
    """The turns as the page gets them, each with its round."""
    counted = _Rounds() if rounds is None else rounds
    return [{**_plain(r), "round": counted.add(r)} for r in records]


def _order(text: str | None) -> Order | None:
    """The order named, None for the moot file's; ValueError for one there isn't."""
    for order in ORDERS:
        if text == order:
            return order
    if text is not None:
        raise ValueError("order is round-robin or open")
    return None


def _without(spec: MootSpec, out: set[str], agents: dict[Path, Agent], *, order: Order) -> MootSpec:
    """The moot in `order`, without the seats named in `out`, and without their roles."""
    kept = tuple(p for p in spec.participants if (p.name or agents[p.agent].name) not in out)
    return replace(
        spec,
        order=order,
        participants=kept,
        president=None if spec.president in out else spec.president,
        scribe=None if spec.scribe in out else spec.scribe,
    )


def _avatars(names: Iterable[object]) -> dict[str, str]:
    """Each name's avatar, as the page takes it. A speaker that isn't a name gets none."""
    return {name: avatars.data_uri(name) for name in names if isinstance(name, str)}


class _AtThePage:
    """The backend of a person's seat: asks them at the page and waits for what they send."""

    name = PERSON

    def __init__(self, bench: Bench) -> None:
        self._bench = bench

    def check(self, spec: AgentSpec, tools: Sequence[Capability] = ()) -> None:
        """Refuse an option a person doesn't take, or a bad wait. Tools are ignored."""
        del tools
        _wait_of(spec)

    def run(
        self, spec: AgentSpec, messages: Sequence[Message], tools: Sequence[Capability]
    ) -> Turn:
        """Take what the person queued or sends, a pass, or the turn failed if they've left."""
        del messages, tools
        return self._bench._ask(spec)


class _Announced:
    """An agent's own backend, saying at the page whose turn it is before taking it."""

    def __init__(self, inner: Backend, bench: Bench) -> None:
        self._inner = inner
        self._bench = bench

    @property
    def name(self) -> str:
        """The backend's own name."""
        return self._inner.name

    def check(self, spec: AgentSpec, tools: Sequence[Capability] = ()) -> None:
        """The backend's own check, where it has one."""
        check = getattr(self._inner, "check", None)
        if callable(check):
            check(spec, tools)

    def run(
        self, spec: AgentSpec, messages: Sequence[Message], tools: Sequence[Capability]
    ) -> Turn:
        """Say whose turn it is, and take it, unless the moot is being stopped.

        A turn that fails on the usage limit is taken again once the limit is waited out, when the
        page's box says to.
        """
        while True:
            self._bench._speaking(spec.name)
            try:
                return self._inner.run(spec, messages, tools)
            except Exception as error:  # the backend's failure: the turn's, unless waited out
                if not self._bench._waited_out(spec.name, str(error)):
                    raise


@dataclass
class _Asked:
    """The person being asked, and what came of it."""

    name: str
    how: str | None = None  # sent, passed, timed out or left
    text: str = ""


class Bench:
    """One moot at a time, its events for the page, and the person's seat between them.

    The events are what the page shows, in order, since the last load or start, which begins them
    afresh under a new `generation`. Everything is guarded by one condition, which wakes the moot's
    thread when the person sends or the moot is stopped, and the page's streams when there's news.
    """

    def __init__(self) -> None:
        self._changed = threading.Condition()
        self._events: list[Event] = []
        self._generation = 0
        self._thread: threading.Thread | None = None
        self._running = False
        self._stopping = False
        self._asked: _Asked | None = None
        self._gone: set[str] = set()
        self._shown = ""  # the moot on the page, by its file
        self._folder: Path | None = None  # its shared folder, if it has one
        self._people: set[str] = set()  # who has a seat at the page in it
        self._queued: dict[tuple[str, str], list[str]] = {}  # by moot and person: kept across runs
        self._waiting_out = False  # whether a usage limit is waited out: the page's box
        self._door: Door | None = None  # the running moot's, if it's open
        self._rounds = _Rounds()  # the running moot's, for each turn and the next
        self._order: Order | None = None  # the running moot's order, and its file's
        self._file_order: Order | None = None
        self._judged = False  # whether the running moot has a judge, which keeps it round-robin
        self._switch_to: Order | None = None  # the order asked for, once the run in this one ends

    @property
    def generation(self) -> int:
        """Which run or load the events are of: one more each time they begin afresh."""
        with self._changed:
            return self._generation

    @property
    def running(self) -> bool:
        """Whether a moot is running: from its start to the event that closes it."""
        with self._changed:
            return self._running

    @property
    def waiting_out_limits(self) -> bool:
        """Whether an agent's turn that fails on the usage limit is waited out and taken again."""
        with self._changed:
            return self._waiting_out

    def join(self, timeout: float | None = None) -> None:
        """Wait for the moot's thread to end."""
        if self._thread is not None:
            self._thread.join(timeout)

    # The events

    def _public(self, event: Event) -> Event:
        """An event as the page gets it, with its clocks read now.

        A person's deadline is the seconds left, and Stop the seconds since it was asked, which a
        page opened during the wait counts on from.
        """
        shown = {k: v for k, v in event.items() if k not in ("_deadline", "_since")}
        now = time.monotonic()
        if "_deadline" in event:
            deadline = event["_deadline"]
            shown["left"] = None if deadline is None else max(0.0, deadline - now)
        if "_since" in event:
            shown["since"] = max(0.0, now - event["_since"])
        return shown

    def _emit(self, event: Event) -> None:
        with self._changed:
            self._events.append(event)
            self._changed.notify_all()

    def _afresh(self, *events: Event) -> None:
        with self._changed:  # reentrant: start calls it holding the lock
            self._generation += 1
            self._events = list(events)
            self._changed.notify_all()

    def events(self) -> list[Event]:
        """Every event since the events last began afresh."""
        with self._changed:
            return [self._public(e) for e in self._events]

    def events_after(
        self, generation: int | None, index: int, timeout: float
    ) -> tuple[int, list[Event], bool]:
        """The events after the first `index` of `generation`, waiting up to `timeout` for one.

        When the events have begun afresh since (or `generation` is None) it's all of them, and
        the flag says so.
        """
        with self._changed:
            if generation != self._generation:
                return self._generation, [self._public(e) for e in self._events], True
            if len(self._events) <= index:
                self._changed.wait(timeout)
            if generation != self._generation:
                return self._generation, [self._public(e) for e in self._events], True
            return generation, [self._public(e) for e in self._events[index:]], False

    # Loading

    def _load(self, path: Path) -> Agent:
        """A participant's agent, a person's seat taken at the page."""
        agent = load_agent(path)
        if agent.spec.backend == PERSON:
            return agent_from(agent.spec, using=_AtThePage(self))
        return agent_from(agent.spec, using=_Announced(agent.backend, self))

    def _about(
        self,
        spec: MootSpec,
        path: str,
        transcript: Transcript,
        seats: Sequence[Seat],
        limit: int | None = None,
    ) -> Event:
        """The moot as the page shows it before its turns.

        `limit` is the run's turn limit, when the run has its own; the page counts the turns and
        rounds against it.
        """
        participants: list[Event] = []
        for seat in seats:
            shown: Event = {"name": seat.name, "person": seat.agent.spec.backend == PERSON}
            if shown["person"]:
                shown["brief"] = seat.agent.spec.instructions
                if "wait" in seat.agent.spec.options:
                    shown["wait"] = seat.agent.spec.options["wait"]
            participants.append(shown)
        return {
            "moot": spec.name,
            "path": path,
            "opening": spec.opening,
            "host": spec.host,
            "participants": participants,
            "transcript": str(transcript.path),
            "shared": None if spec.shared is None else str(spec.shared),
            "order": spec.order,
            "limit": spec.stop.turns if limit is None else limit,
            "president": spec.president,
            "scribe": spec.scribe,
            "judge": None if spec.judge is None else spec.judge.name,
            "avatars": _avatars([spec.host, *(seat.name for seat in seats), *_judge_named(spec)]),
        }

    def _queue_event(self, name: str) -> Event:
        texts = list(self._queued.get((self._shown, name), ()))
        return {"kind": "queued", "name": name, "texts": texts, "left": name in self._gone}

    def _show(self, about: Event) -> None:
        """Add the event that shows a moot, then its people's queues. The caller holds the lock."""
        self._shown = str(Path(about["path"]).resolve())
        self._folder = Path(about["shared"]) if about.get("shared") else None
        self._people = {p["name"] for p in about["participants"] if p["person"]}
        self._emit(about)
        for name in sorted(self._people):
            if (self._shown, name) in self._queued:
                self._emit(self._queue_event(name))

    def load(self, path: str) -> str | None:
        """Show a moot, checked as `check` checks it, or a transcript to read. None, or why not."""
        with self._changed:
            if self._running:
                return "a moot is running; stop it first"
            generation = self._generation
        refusal: str | None = None
        try:
            if path.endswith(".jsonl"):
                beside = Path(path).resolve().parent / "shared"  # where a moot's is, unless told
                turns = _read(Path(path))
                event = {
                    "kind": "transcript",
                    "path": path,
                    "turns": turns,
                    "shared": str(beside) if beside.is_dir() else None,
                    "avatars": _avatars(t["speaker"] for t in turns),
                }
            else:
                spec = read_moot(path)
                transcript = Transcript(Path(path).parent / f"{spec.name}.jsonl")
                seats = seats_for(spec, self._load)
                check_seats([*seats, *judges(spec, self._load)])
                about = self._about(spec, path, transcript, seats)
                earlier = earlier_turns(spec, transcript)
                if not _writable(transcript.path):
                    raise ValueError(f"{transcript.path} can't be written")
                about["avatars"] |= _avatars(r.speaker for r in earlier)
                event = {
                    "kind": "loaded",
                    **about,
                    "turns": _numbered(earlier, _Rounds(_judge_named(spec))),
                    "going_on": _going_on(spec, transcript.path, earlier),
                }
        except CANNOT_RUN as error:
            refusal = f"{path}: {error}"
            event = {"kind": "refused", "error": refusal}
        with self._changed:
            if self.running:  # started while this was checking, and the page is the run's
                return "a moot is running; stop it first"
            if self._generation != generation:
                return "another file was loaded or run meanwhile; load this one again"
            if event["kind"] == "loaded":
                self._afresh()
                self._show(event)
            else:
                beside_it = event.get("shared")
                self._folder = Path(beside_it) if isinstance(beside_it, str) else None
                self._afresh(event)
        return refusal

    # The shared folder

    def shared_files(self) -> Event | None:
        """The shown moot's shared folder and its files, or None when it has none."""
        with self._changed:
            folder = self._folder
        if folder is None:
            return None
        listed = [{"file": f, "size": size} for f, (_, size) in sorted(files_in(folder).items())]
        return {"folder": str(folder), "files": listed}

    def shared_file(self, file: str) -> tuple[int, Event]:
        """A file of the shared folder as text, with the status to send.

        404 for one that isn't a file inside the folder (a link, a path out of it), 413 for one too
        big to show, 415 for one that isn't text.
        """
        with self._changed:
            folder = self._folder
        if folder is None or file not in files_in(folder):  # inside, not hidden, not a link
            return 404, {"error": f"{file}: no such file in the shared folder"}
        path = folder / file
        try:
            if path.stat().st_size > LARGEST_SHARED:
                return 413, {"error": f"{file} is too big to show here"}
            text = path.read_bytes().decode("utf-8")
        except UnicodeDecodeError:
            return 415, {"error": f"{file} isn't text"}
        except OSError:  # gone since it was listed, or not ours to read
            return 404, {"error": f"{file}: no such file in the shared folder"}
        return 200, {"file": file, "text": text}

    # Running

    def start(
        self,
        path: str,
        turns: int | None = None,
        pace: float | None = None,
        order: str | None = None,
    ) -> str | None:
        """Run the moot at `path` in a thread of its own, going on from its transcript.

        `turns`, `pace` and `order` override the moot file's for this run; the file isn't changed.
        """
        try:
            chosen = _order(order)
        except ValueError as error:
            return str(error)
        if turns is not None and turns < 1:
            return "turns is a whole number above zero"
        if pace is not None and not 0 <= pace <= threading.TIMEOUT_MAX:  # NaN fails it too
            return f"pace is a number of seconds, zero or more, up to {threading.TIMEOUT_MAX:.0f}"
        with self._changed:
            if self._running:
                return "a moot is already running; stop it first"
            self._running = True
            self._stopping = False
            self._asked = None
            self._door = None
            self._switch_to = None
            self._thread = threading.Thread(
                target=self._hold, args=(path, turns, pace, chosen), name="moot", daemon=True
            )
            self._afresh()
            self._thread.start()  # inside the lock: a second start can't come between
        return None

    def _hold(self, path: str, turns: int | None, pace: float | None, order: Order | None) -> None:
        """Run the moot, and run it again from its transcript in another order when switched."""
        token = otel_context.attach(started_in())
        over: Event = {"kind": "failed", "error": "the moot's thread ended early"}
        agents: dict[Path, Agent] = {}  # as the run loaded them
        door: Door | None = None
        switched: Order | None = None  # the order just switched to, said once the page is drawn
        out: set[str] = set()  # unseated, or people who left: out of the runs after a switch
        try:
            spec = read_moot(path)
            held = replace(spec, order=order or spec.order)
            transcript = Transcript(Path(path).parent / f"{spec.name}.jsonl")

            def load(agent: Path) -> Agent:
                agents[agent] = self._load(agent)
                return agents[agent]

            def opened() -> None:
                seats = [Seat(p, agents[p.agent]) for p in held.participants]
                with self._changed:
                    self._rounds = _Rounds(_judge_named(held))  # counted again from the transcript
                    self._show(
                        {"kind": "opened", **self._about(held, path, transcript, seats, turns)}
                    )
                    if door is not None:  # what was sent before it started goes in now
                        for name in sorted(self._people):
                            queued = self._queued.pop((self._shown, name), None)
                            if queued:
                                door.send(name, "\n\n".join(queued))
                                self._emit(self._queue_event(name))
                    if switched is not None and not any(True for _ in transcript):
                        self._emit({"kind": "switched", "order": switched})

            def resumed(earlier: Sequence[Record]) -> None:
                self._emit(
                    {
                        "kind": "earlier",
                        "turns": _numbered(earlier, self._rounds),
                        "avatars": _avatars(r.speaker for r in earlier),
                    }
                )
                if switched is not None:  # after the turns it was switched after
                    self._emit({"kind": "switched", "order": switched})

            while True:
                door = Door() if held.order == "open" else None
                with self._changed:
                    self._door = door
                    self._order, self._file_order = held.order, spec.order
                    self._judged = spec.judge is not None
                    if (
                        door is not None and self._stopping
                    ):  # Stop during the switch: it stops at once
                        door.stop()
                with exporting() as tracer:
                    outcome = run(
                        held,
                        transcript,
                        load=load,
                        sleep=self._sleep,
                        watch=self._turned,
                        opened=opened,
                        resumed=resumed,
                        turns=turns,
                        pace=pace,
                        tracer=tracer,
                        door=door,
                        doing=self._doing,
                    )
                with self._changed:
                    to, self._switch_to = self._switch_to, None
                    if to is None or outcome.stopped_by != "request":
                        break  # stopped, or ended for its own reason first
                    out |= set(outcome.unseated) | self._gone
                    held = _without(spec, out, agents, order=to)
                    if not held.participants:
                        break  # no one left to go on
                    self._keep_left(door)
                    self._door = None  # until the next run's: what's sent meanwhile is queued
                    self._stopping = False
                    self._asked = None
                    self._afresh()  # the page is drawn again, as the new run goes on
                switched = to
            if outcome.stopped_by == "request":
                over = {"kind": "stopped", "transcript": str(transcript.path)}
            else:
                over = {"kind": "ended", "summary": _summary(outcome, transcript.path)}
        except CANNOT_RUN as error:
            over = {"kind": "refused", "error": f"{path}: {error}"}
        except Exception as error:  # the page is the only one to tell
            over = {"kind": "failed", "error": f"{type(error).__name__}: {error}"}
        finally:
            otel_context.detach(token)
            with self._changed:  # in one step: no call finds it running after its closing event
                self._running = False
                self._door = None
                self._order = self._file_order = self._switch_to = None
                self._judged = False
                self._keep_left(door)
                self._gone.clear()  # every seat open again next time, as a resumed moot's are
                self._emit(over)

    def _keep_left(self, door: Door | None) -> None:
        """Keep for the next run what a person sent that didn't go in. The caller holds the lock."""
        for name, text in door.left() if door is not None else ():
            self._queued.setdefault((self._shown, name), []).append(text)
            self._emit(self._queue_event(name))

    def _stopping_now(self) -> bool:
        """Whether Stop has been asked for; the caller holds the condition, or doesn't need to."""
        return self._stopping

    def _check_stopping(self) -> None:
        with self._changed:
            if self._stopping:
                raise StopRequested

    def _speaking(self, name: str) -> None:
        self._check_stopping()
        with self._changed:
            if self._door is None:  # an open moot's seats say what they're doing themselves
                self._emit({"kind": "speaking", "name": name, "round": self._rounds.of(name)})

    def _doing(self, name: str, what: str) -> None:
        """What a seat of an open moot is doing: writing, looking again, quiet or dropped."""
        self._emit({"kind": "doing", "name": name, "what": what})

    def _turned(self, record: Record) -> None:
        with self._changed:
            self._emit(
                {"kind": "turn", "record": {**_plain(record), "round": self._rounds.add(record)}}
            )
        self._check_stopping()

    def _sleep(self, seconds: float) -> None:
        """The pace's wait, cut short by Stop."""
        end = time.monotonic() + seconds
        with self._changed:
            while not self._stopping and (left := end - time.monotonic()) > 0:
                self._changed.wait(left)
        self._check_stopping()

    def wait_out_limits(self, *, on: bool) -> None:
        """Tick or untick the box: at once, a wait in progress included, and every page told."""
        with self._changed:
            self._waiting_out = on
            self._emit({"kind": "limits", "wait": on})

    def _waited_out(self, name: str, said: str) -> bool:
        """Wait out the usage limit `said` tells, if it is one and the box is ticked; True if done.

        The wait is until the limit's reset time and a margin, or `RETRY_EVERY` when it gives none
        or gives one already past, read against the clock: a machine that sleeps through it tries
        the turn again on waking. Each wait is an event on the turn's span, which is the current
        one. Stop ends it with `StopRequested`; unticking the box, or a switch, with False.
        """
        if not hit_limit(said):
            return False
        with self._changed:
            if not self._ticked():
                return False
            now = _now()
            reset = reset_of(said, now)
            until = None if reset is None else reset + timedelta(seconds=RESET_MARGIN)
            if until is None or until <= now:  # none given, or the limit outlived it
                reset, until = None, now + timedelta(seconds=RETRY_EVERY)
            shown = until.isoformat(timespec="seconds")
            trace.get_current_span().add_event(
                "council_of_the_wise.usage_limit",
                {"council_of_the_wise.retry_at": shown, "exception.message": said},
            )
            self._emit(
                {
                    "kind": "limited",
                    "name": name,
                    "until": shown,
                    "reset": reset is not None,
                    "error": said,
                }
            )
            while (left := (until - _now()).total_seconds()) > 0:
                if self._stopping_now():
                    raise StopRequested
                if not self._ticked() or self._switch_to is not None:  # a switch, as unticking
                    return False
                self._changed.wait(min(left, LONGEST_NAP))
            if self._stopping_now():
                raise StopRequested
            return self._ticked()

    def _ticked(self) -> bool:
        """Whether the box for usage limits is ticked; the caller holds the condition."""
        return self._waiting_out

    def stop(self) -> str | None:
        """Stop the moot once the turn in progress is written, or at once if a person is asked."""
        with self._changed:
            if not self._running:
                return "no moot is running"
            # Asked twice, the first Stop's clock stands. A switch stops too, and Stop takes it over
            if self._stopping and self._switch_to is None:
                return None
            self._switch_to = None  # a switch asked for and not yet made is a Stop now
            self._stopping = True
            if self._door is not None:
                self._door.stop()
            self._events.append(
                {"kind": "stopping", "open": self._door is not None, "_since": time.monotonic()}
            )
            self._changed.notify_all()
        return None

    def switch(self, order: str | None) -> str | None:
        """Go on in another order: None is the moot file's. The run ends, then goes on in it.

        Round-robin ends as Stop ends it, once the turn in progress is written. Open ends once the
        replies being written are posted, with no second look. The turns go on from the transcript.
        """
        try:
            chosen = _order(order)
        except ValueError as error:
            return str(error)
        with self._changed:
            if not self._running:
                return "no moot is running; an order for the next run goes with Start"
            if self._stopping and self._switch_to is None:
                return "the moot is stopping"
            to = chosen or self._file_order
            if to is None or (self._switch_to is None and to == self._order):
                return None  # it's in that order already
            if to == "open" and self._judged:
                return JUDGE_OPEN
            self._switch_to = to
            if self._door is not None:
                self._door.finish()
            else:
                self._stopping = True
            self._emit({"kind": "switching", "order": to, "open": self._door is not None})
            self._changed.notify_all()
        return None

    # The person

    def _ask(self, spec: AgentSpec) -> Turn:
        """The person's turn: what they've queued, as one message, or what they're asked for."""
        wait = _wait_of(spec)
        name = spec.name
        with self._changed:
            if name in self._gone:
                raise TurnFailed(f"{name}: left the moot")
            if self._stopping_now():
                raise StopRequested
            queued = self._queued.pop((self._shown, name), None)
            if queued:
                self._emit(self._queue_event(name))
                return Turn(text="\n\n".join(queued), model=PERSON)
            deadline = None if wait is None else time.monotonic() + wait
            asked = self._asked = _Asked(name)
            self._emit({"kind": "asking", "name": name, "_deadline": deadline})
            while asked.how is None:
                if self._stopping_now():
                    self._asked = None
                    raise StopRequested
                if deadline is None:
                    self._changed.wait()
                elif (left := deadline - time.monotonic()) > 0:
                    self._changed.wait(left)
                else:
                    asked.how = "timed out"
            self._asked = None
            self._events.append({"kind": "answered", "name": name, "how": asked.how})
            self._changed.notify_all()
        if asked.how == "left":
            raise TurnFailed(f"{name}: left the moot")
        return Turn(text=asked.text, model=PERSON)

    def send(self, name: str, text: str) -> str | None:
        """Send the person's message: their turn if they're being asked, else queued for their next.

        Blank, it passes their turn, and between turns it's refused. In an open moot that's running
        it goes in at once, and blank is refused.
        """
        lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
        said = "\n".join(line.rstrip() for line in lines).strip("\n")
        with self._changed:
            if name not in self._people:
                return f"no person here is named {name}"
            if name in self._gone:
                return f"{name} left the moot; send when it's run again"
            asked = self._asked
            if self._door is not None:
                if not said:
                    return "nothing to send"
                self._door.send(name, said)
            elif asked is not None and asked.name == name and asked.how is None:
                asked.text = said
                asked.how = "sent" if said else "passed"
                self._changed.notify_all()
            elif said:
                self._queued.setdefault((self._shown, name), []).append(said)
                self._emit(self._queue_event(name))
            else:
                return f"nothing to send; passing waits for {name}'s turn"
        return None

    def leave(self, name: str) -> str | None:
        """The person leaves the run: their turn now, if it is, and every later one fail."""
        if not name:
            return "leave as whom?"
        with self._changed:
            if not self._running:
                return "no moot is running"
            self._gone.add(name)
            if self._door is not None:  # an open moot stops waiting on them
                self._door.leave(name)
            if (self._shown, name) in self._queued:
                self._emit(self._queue_event(name))  # kept for the next run, and said so
            asked = self._asked
            if asked is not None and asked.name == name and asked.how is None:
                asked.how = "left"
            self._changed.notify_all()
        return None


def _read(path: Path) -> list[Event]:
    """A transcript's turns, to read: each line must be one."""
    records = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            records.append(Record.from_json(line))
        except (ValueError, TypeError, KeyError, AttributeError) as error:
            raise ValueError(f"line {number} isn't a turn: {error}") from error
    return _numbered(records)


# The server


class _Http(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, port: int, bench: Bench, token: str) -> None:
        super().__init__(("127.0.0.1", port), _Handler)
        self.bench = bench
        self.token = token


class _RefusedError(ValueError):
    """A call that isn't well formed: a 400, with why."""


def _field(body: dict[str, Any], key: str, kind: type | tuple[type, ...], *, needed: bool) -> Any:
    value = body.get(key)
    if value is None and not needed:
        return None
    if isinstance(value, bool) or not isinstance(value, kind):
        raise _RefusedError(f"{key!r} is missing or the wrong kind")
    return value


class _Handler(BaseHTTPRequestHandler):
    server: _Http

    def log_message(self, format: str, *args: Any) -> None:
        """Quiet: the page shows what happens."""
        del format, args

    def _allowed(self, token: str | None) -> bool:
        port = self.server.server_address[1]
        hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        if self.headers.get("Host") not in hosts or token is None:
            return False
        return hmac.compare_digest(token.encode(), self.server.token.encode())

    def _send(self, status: int, body: bytes, kind: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, data: object) -> None:
        self._send(status, json.dumps(data).encode(), "application/json")

    def do_GET(self) -> None:
        """The page, its events, the usage-limit box, and the shared folder's files."""
        url = urlsplit(self.path)
        token = parse_qs(url.query).get("token", [None])[0]
        if not self._allowed(token):
            self._json(403, {"error": "not allowed"})
        elif url.path == "/":
            page = resources.files(__package__).joinpath("ui.html").read_bytes()
            self._send(200, page, "text/html; charset=utf-8")
        elif url.path == "/events":
            self._stream()
        elif url.path == "/limits":
            self._json(200, {"wait": self.server.bench.waiting_out_limits})
        elif url.path == "/shared":
            self._shared(parse_qs(url.query).get("file", [None])[0])
        else:
            self._json(404, {"error": "no such page"})

    def _shared(self, file: str | None) -> None:
        bench = self.server.bench
        if file is None:
            listing = bench.shared_files()
            if listing is None:
                self._json(404, {"error": "the moot shown has no shared folder"})
            else:
                self._json(200, listing)
            return
        status, data = bench.shared_file(file)
        self._json(status, data)

    def _stream(self) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        bench = self.server.bench
        generation: int | None = None
        index = 0
        try:
            while True:
                generation, events, afresh = bench.events_after(generation, index, KEEP_ALIVE)
                if afresh:
                    index = 0
                    self.wfile.write(b'data: {"kind": "reset"}\n\n')
                for event in events:
                    self.wfile.write(f"data: {json.dumps(event)}\n\n".encode())
                index += len(events)
                if not events and not afresh:
                    self.wfile.write(b": still here\n\n")
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            return

    def do_POST(self) -> None:
        """Load, start, stop, switch, send, leave, and the box for usage limits."""
        if not self._allowed(self.headers.get(TOKEN_HEADER)):
            self._json(403, {"error": "not allowed"})
            return
        bench = self.server.bench
        try:
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length) or b"{}")
            if not isinstance(body, dict):
                raise _RefusedError("the body is a JSON object")
            path = urlsplit(self.path).path
            if path == "/load":
                refusal = bench.load(_field(body, "path", str, needed=True))
            elif path == "/start":
                refusal = bench.start(
                    _field(body, "path", str, needed=True),
                    _field(body, "turns", int, needed=False),
                    _field(body, "pace", (int, float), needed=False),
                    _field(body, "order", str, needed=False),
                )
            elif path == "/switch":
                refusal = bench.switch(_field(body, "order", str, needed=False))
            elif path == "/stop":
                refusal = bench.stop()
            elif path == "/send":
                refusal = bench.send(
                    _field(body, "name", str, needed=True), _field(body, "text", str, needed=True)
                )
            elif path == "/leave":
                refusal = bench.leave(_field(body, "name", str, needed=True))
            elif path == "/limits":
                if not isinstance(body.get("wait"), bool):
                    raise _RefusedError("'wait' is missing or the wrong kind")
                bench.wait_out_limits(on=body["wait"])
                refusal = None
            else:
                self._json(404, {"error": "no such call"})
                return
        except (ValueError, _RefusedError) as error:  # JSON's own errors are ValueErrors
            self._json(400, {"error": str(error)})
            return
        if refusal is None:
            self._json(200, {"ok": True})
        else:
            self._json(409, {"error": refusal})


class Server:
    """The bench's page and calls, served on 127.0.0.1 in a thread of their own."""

    def __init__(self, bench: Bench, port: int) -> None:
        self.token = secrets.token_urlsafe(24)
        self._http = _Http(port, bench, self.token)
        self._thread = threading.Thread(target=self._http.serve_forever, name="ui", daemon=True)
        self._thread.start()

    @property
    def port(self) -> int:
        """The port it listens on: the one asked for, or the one the system gave for 0."""
        return self._http.server_address[1]

    @property
    def url(self) -> str:
        """The page's address, with the token."""
        return f"http://127.0.0.1:{self.port}/?token={self.token}"

    def wait(self) -> None:
        """Block until the server is closed; Ctrl-C still reaches the caller."""
        while self._thread.is_alive():
            self._thread.join(0.5)

    def close(self) -> None:
        """Stop serving, and let go of the port."""
        self._http.shutdown()
        self._http.server_close()


def serve(bench: Bench, port: int = 8765) -> Server:
    """Serve the bench's page on 127.0.0.1 at `port` (0 for any free one)."""
    return Server(bench, port)


def main(moot: str | None, port: int, browser: bool) -> int:
    """Serve the bench until Ctrl-C, showing `moot` first if given. Returns the exit code."""
    bench = Bench()
    try:
        server = serve(bench, port)
    except OSError as error:
        sys.stderr.write(f"can't serve on port {port}: {error}\n")
        return 1
    if moot:
        bench.load(moot)  # a refusal shows on the page
    sys.stderr.write(f"The bench is at {server.url}\nCtrl-C stops it.\n")
    if browser:
        webbrowser.open(server.url)
    try:
        server.wait()
    except KeyboardInterrupt:
        if bench.stop() is None:
            sys.stderr.write("stopping after the turn in progress; Ctrl-C again quits now\n")
            with contextlib.suppress(KeyboardInterrupt):
                while bench.running:
                    bench.join(0.5)
        server.close()
        sys.stderr.write("stopped by Ctrl-C\n")
        return 130
    return 0
