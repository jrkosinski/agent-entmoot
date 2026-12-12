"""The scheduler: turns the participants at the pace, and writes each turn to the transcript."""

from __future__ import annotations

import secrets
import time
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from agent_commons import Agent, Message
from agent_commons import load as load_agent

from .spec import MootSpec, Participant
from .transcript import Record, Transcript

Loader = Callable[[Path], Agent]
Sleeper = Callable[[float], None]
Clock = Callable[[], datetime]
Watcher = Callable[[Record], None]

StoppedBy = Literal["turns", "phrase", "error"]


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


def seats_for(spec: MootSpec, load: Loader = load_agent) -> tuple[Seat, ...]:
    """Load every participant's agent. Names must be distinct; the transcript keys on them."""
    seats = tuple(Seat(p, load(p.agent)) for p in spec.participants)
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


def participants_of(spec: MootSpec, load: Loader = load_agent) -> Sequence[str]:
    """The participants' names, with their agents loaded and each backend's check passed.

    A backend's check refuses what its run would: a pod that isn't there, a Claude Code that can't
    be found, a missing extra. It's the backend each seat will run on, whatever `load` gave it.
    Raises what the check raises.
    """
    seats = seats_for(spec, load)
    for seat in seats:
        check = getattr(seat.agent.backend, "check", None)
        if callable(check):
            check(seat.agent.spec)
    return [s.name for s in seats]
