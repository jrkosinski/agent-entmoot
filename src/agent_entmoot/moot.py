"""The scheduler: turns the participants at the pace, and writes each turn to the transcript."""

from __future__ import annotations

import secrets
import time
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from agent_commons import Agent, BackendUnavailable, Message, SpecError, agent_from
from agent_commons import load as load_agent

from .spec import MootSpec, Participant
from .transcript import Record, Transcript

Loader = Callable[[Path], Agent]
Sleeper = Callable[[float], None]
Clock = Callable[[], datetime]
Watcher = Callable[[Record], None]

StoppedBy = Literal["turns", "phrase", "error"]


class MootCannotRunError(ValueError):
    """Participants whose backends say they can't run, each named, one a line."""


@dataclass(frozen=True)
class Outcome:
    """How a run ended."""

    turns: int
    failed: int
    stopped_by: StoppedBy
    trace_id: str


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

    Names must be distinct; the transcript keys on them.
    """
    seats = tuple(_seated(p, load) for p in spec.participants)
    names = [s.name for s in seats]
    doubled = sorted({n for n in names if names.count(n) > 1})
    if doubled:
        raise ValueError(f"two participants share a name: {', '.join(doubled)}")
    if spec.host in names:
        raise ValueError(f"a participant has the host's name, {spec.host!r}")
    return seats


def _now() -> datetime:
    return datetime.now(UTC)


def _record(
    spec: MootSpec, turn: int, at: datetime, seat: Seat, trace: str, **rest: object
) -> Record:
    return Record(
        moot=spec.name,
        turn=turn,
        at=at.isoformat(timespec="seconds"),
        speaker=seat.name,
        trace_id=trace,
        span_id=secrets.token_hex(8),
        **rest,  # type: ignore[arg-type]
    )


def run(
    spec: MootSpec,
    transcript: Transcript,
    *,
    load: Loader = load_agent,
    sleep: Sleeper = time.sleep,
    now: Clock = _now,
    watch: Watcher | None = None,
    turns: int | None = None,
    pace: float | None = None,
) -> Outcome:
    """Hold the moot: every participant in turn until the stop rule says so.

    `load`, `sleep` and `now` are swapped in tests. `watch` is called with each record as it's
    written. `turns` and `pace` override the spec's.
    """
    seats = seats_for(spec, load)
    check_seats(seats)
    most = spec.stop.turns if turns is None else turns
    wait = spec.pace if pace is None else pace
    trace = secrets.token_hex(16)
    messages: list[Message] = [Message(spec.host, spec.opening)]
    failed = 0
    stopped_by: StoppedBy = "turns"
    taken = 0
    for turn in range(1, most + 1):
        seat = seats[(turn - 1) % len(seats)]
        at = now()
        try:
            result = seat.agent.run(messages, seat.participant.tools)
        except Exception as error:  # a participant's failure is a fact of the conversation
            failed += 1
            reason = f"{type(error).__name__}: {error}"
            record = _record(spec, turn, at, seat, trace, text="", ok=False, error=reason)
        else:
            record = _record(
                spec,
                turn,
                at,
                seat,
                trace,
                text=result.text,
                actions=tuple(asdict(a) for a in result.actions),
                model=result.model,
                input_tokens=result.usage.input_tokens,
                output_tokens=result.usage.output_tokens,
            )
            messages.append(Message(seat.name, result.text))
        transcript.append(record)
        taken = turn
        if watch is not None:
            watch(record)
        if not record.ok and spec.on_error == "stop":
            stopped_by = "error"
            break
        if record.ok and spec.stop.phrase and spec.stop.phrase in record.text:
            stopped_by = "phrase"
            break
        if turn < most and wait > 0:
            sleep(wait)
    return Outcome(turns=taken, failed=failed, stopped_by=stopped_by, trace_id=trace)


def check_seats(seats: Sequence[Seat]) -> None:
    """Ask each seat's backend whether it can run the seat's agent; raise naming every refusal.

    It's the backend the seat will run on, whatever loaded it. A check refuses what the backend's
    run would on the spec alone: a pod that isn't there, a Claude Code that can't be found. Tools
    the moot grants aren't checked until their turn, since agent-commons' check takes no tools.
    """
    refused = []
    for seat in seats:
        check = getattr(seat.agent.backend, "check", None)
        if not callable(check):
            continue
        try:
            check(seat.agent.spec)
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
    """The participants' names, with their agents loaded and each backend's check passed."""
    seats = seats_for(spec, load)
    check_seats(seats)
    return [s.name for s in seats]
