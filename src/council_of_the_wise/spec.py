"""The moot spec: who takes part, who speaks when, how fast, and when it stops.

    name: hello
    opening: Say what you came to say, in a sentence.
    host: host                      # who the opening is from; "host" when left out
    participants:
      - agent: agents/greeter.yaml  # an agent-commons spec, relative to this file
      - agent: agents/poet.yaml
        name: bard                  # how the transcript names them; the agent's name when left out
        tools:                      # granted for the conversation, as agent-commons writes them,
          - MCP: {command: pod-server, args: [../pods/shop-data], id: shop-data}  # ./ from here
    order: round-robin              # each in turn, the default; or open: everyone replies at once
    pace: 2                         # seconds between turns; in an open moot, the seconds a seat
                                    # rests after it posts; 0 when left out
    president: bard                 # a seat that keeps the conversation orderly; with one, only
                                    # its turn ends the moot at the phrase
    scribe: greeter                 # a seat that keeps the record in the shared folder
    stop:
      turns: 9                      # the most turns; required
      phrase: Goodbye               # also stop once a turn contains this
      minutes: 90                   # also stop once a run has gone on this long
    on_error: continue              # skip a failed turn; stop, the default, ends the moot there
    failures_in_a_row: 3            # under continue, a participant whose turns fail this many times
                                    # running loses its seat; 3 when left out
    cut_actions_at: 4000            # characters of each piece of text in an action's input and
                                    # result the transcript keeps; 4000 when left out
    shared: shared                  # a folder every seat is told of and a pod seat may write in,
                                    # relative to this file; ./shared when left out, false for none
    draft: plan.md                  # a file in the shared folder that holds the moot's current
                                    # answer; each turn is shown it and says where it stands
    judge:                          # an agent out of the order that reads the moot and steers it
      agent: agents/judge.yaml      # back to its question; in round-robin only
      every: 6                      # read after this many of the seats' turns; required
      name: judge                   # how the transcript names it; "judge" when left out

An unknown key is refused.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from types import MappingProxyType
from typing import Any, Literal

import yaml
from agent_commons import Capability, SpecError, parse_spec

DEFAULT_HOST = "host"
Order = Literal["round-robin", "open"]
ORDERS: tuple[Order, ...] = ("round-robin", "open")
ON_ERROR = ("stop", "continue")
DEFAULT_FAILURES_IN_A_ROW = 3  # Gastown blocks a worker respawned three times
DEFAULT_CUT_ACTIONS_AT = 4000  # a pod's answer whole, most times; a file it read, not

WHOLE_FAILURES = "'failures_in_a_row' must be a whole number, one or more"
WHOLE_CHARACTERS = "'cut_actions_at' must be a whole number of characters, one or more"
SHARED_FOLDER = "'shared' must be a folder's path, or false for no shared folder"
DRAFT_INSIDE = "'draft' must name a file inside the shared folder, by its path in it"
DRAFT_NEEDS_SHARED = "'draft' is a file in the shared folder, and this moot has none"
DEFAULT_SHARED = "shared"  # beside the moot file
DEFAULT_JUDGE = "judge"
WHOLE_EVERY = "'judge.every' must be a whole number of turns, one or more"
JUDGE_OPEN = "'judge' reads in round-robin only: an open moot has no turns to read after"
MOST_MINUTES = 525_600.0 * 100  # a century: past that, a time limit is no limit

KNOWN_KEYS = frozenset(
    {"name", "opening", "host", "participants", "order", "pace", "stop", "on_error"}
    | {"failures_in_a_row", "cut_actions_at", "shared", "president", "scribe", "draft", "judge"}
    | {"blind_first_round"}
)
PARTICIPANT_KEYS = frozenset({"agent", "name", "tools"})
JUDGE_KEYS = frozenset({"agent", "name", "every"})
STOP_KEYS = frozenset({"turns", "phrase", "minutes"})


class MootSpecError(ValueError):
    """A moot spec that can't be used, and why."""


@dataclass(frozen=True)
class Participant:
    """One agent in the conversation."""

    agent: Path
    name: str | None = None
    tools: tuple[Capability, ...] = ()


@dataclass(frozen=True)
class Judge:
    """An agent out of the order that reads the moot after every `every` turns of the seats."""

    agent: Path
    every: int
    name: str = DEFAULT_JUDGE

    def __post_init__(self) -> None:
        """How often, checked here too, for a judge built in code."""
        _count(self.every, WHOLE_EVERY)


@dataclass(frozen=True)
class Stop:
    """When the conversation ends."""

    turns: int
    phrase: str | None = None
    minutes: float | None = None  # how long a run may go on


@dataclass(frozen=True)
class MootSpec:
    """One conversation, as its file describes it."""

    name: str
    opening: str
    participants: tuple[Participant, ...]
    stop: Stop
    host: str = DEFAULT_HOST
    order: Order = "round-robin"
    pace: float = 0.0
    on_error: Literal["stop", "continue"] = "stop"
    path: Path | None = None
    failures_in_a_row: int = DEFAULT_FAILURES_IN_A_ROW
    cut_actions_at: int = DEFAULT_CUT_ACTIONS_AT
    shared: Path | None = None  # the shared folder, resolved; None for none
    president: str | None = None  # the seat that keeps the conversation orderly
    scribe: str | None = None  # the seat that keeps the record in the shared folder
    draft: Path | None = None  # the file in the shared folder that holds the current answer
    judge: Judge | None = None  # the agent that reads the moot and steers it back
    blind_first_round: bool = False  # each seat answers the opening before it sees another's turn

    def __post_init__(self) -> None:
        """The counts and the draft checked here too, for a spec built in code."""
        _count(self.failures_in_a_row, WHOLE_FAILURES)
        _count(self.cut_actions_at, WHOLE_CHARACTERS)
        if self.draft is not None:
            if self.shared is None:
                raise MootSpecError(DRAFT_NEEDS_SHARED)
            outside = ".." in self.draft.parts or not self.draft.is_relative_to(self.shared)
            if self.draft == self.shared or outside:
                raise MootSpecError(DRAFT_INSIDE)


def _count(value: object, refusal: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise MootSpecError(refusal)
    return value


def _mapping(value: object, what: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping) or not all(isinstance(k, str) for k in value):
        raise MootSpecError(f"{what} must be a mapping with string keys")
    return value


def _known(mapping: Mapping[str, Any], known: frozenset[str], what: str) -> None:
    unknown = sorted(set(mapping) - known)
    if unknown:
        raise MootSpecError(f"{what} has keys this package doesn't know: {', '.join(unknown)}")


def _text(mapping: Mapping[str, Any], key: str, what: str, default: str | None = None) -> str:
    value = mapping.get(key, default)
    if not isinstance(value, str) or not value.strip():
        raise MootSpecError(f"{what} needs {key!r}, a non-empty string")
    return value


def _from_moot(path: object, folder: Path | None) -> object:
    """A path beginning ./ or ../ is relative to the moot file, as a spec's are to the spec."""
    if folder is None or not isinstance(path, str) or not path.startswith(("./", "../")):
        return path
    return str((folder / path).resolve())


def _granted(capability: Capability, folder: Path | None) -> Capability:
    """An MCP server started here, with its command and args relative to the moot file."""
    settings = dict(capability.settings)
    if capability.kind != "MCP" or "command" not in settings:
        return capability
    settings["command"] = _from_moot(settings["command"], folder)
    if isinstance(settings.get("args"), list):
        settings["args"] = [_from_moot(arg, folder) for arg in settings["args"]]
    return replace(capability, settings=MappingProxyType(settings))


def _shared(mapping: Mapping[str, Any], folder: Path | None) -> Path | None:
    """The shared folder: as given, else beside the moot file; None when it's false or null."""
    if "shared" not in mapping:
        return folder / DEFAULT_SHARED if folder is not None else None
    value = mapping["shared"]
    if value is None or value is False:
        return None
    if not isinstance(value, str) or not value.strip():
        raise MootSpecError(SHARED_FOLDER)
    path = Path(value).expanduser()
    if not path.is_absolute():
        if folder is None:
            raise MootSpecError("'shared' is relative, and a moot with no file has no folder")
        path = folder / path
    return path.resolve()


def _draft(mapping: Mapping[str, Any], shared: Path | None) -> Path | None:
    """The draft's path, resolved inside the shared folder; None when the moot names none."""
    if "draft" not in mapping:
        return None
    if shared is None:
        raise MootSpecError(DRAFT_NEEDS_SHARED)
    value = mapping["draft"]
    if not isinstance(value, str) or not value.strip() or Path(value).is_absolute():
        raise MootSpecError(DRAFT_INSIDE)
    inside = shared.resolve()
    path = (inside / value).resolve()
    if path == inside or not path.is_relative_to(inside):
        raise MootSpecError(DRAFT_INSIDE)
    return shared / path.relative_to(inside)


def _tools(value: object, what: str, folder: Path | None) -> tuple[Capability, ...]:
    if value is None:
        return ()
    if not isinstance(value, list):
        raise MootSpecError(f"{what}.tools must be a list")
    try:
        probe = parse_spec({"name": "p", "instructions": "p", "capabilities": value})
    except SpecError as error:
        raise MootSpecError(f"{what}.tools: {error}") from error
    return tuple(_granted(c, folder) for c in probe.capabilities)


def _participant(item: object, position: int, folder: Path | None) -> Participant:
    what = f"participants[{position}]"
    mapping = _mapping(item, what)
    _known(mapping, PARTICIPANT_KEYS, what)
    agent = Path(_text(mapping, "agent", what))
    if folder is not None and not agent.is_absolute():
        agent = folder / agent
    name = mapping.get("name")
    if name is not None:
        name = _text(mapping, "name", what)
    return Participant(agent=agent, name=name, tools=_tools(mapping.get("tools"), what, folder))


def _judge(mapping: Mapping[str, Any], folder: Path | None) -> Judge | None:
    """The judge, its agent's path relative to the moot file; None when the moot names none."""
    if "judge" not in mapping:
        return None
    judge = _mapping(mapping["judge"], "'judge'")
    _known(judge, JUDGE_KEYS, "'judge'")
    agent = Path(_text(judge, "agent", "'judge'"))
    if folder is not None and not agent.is_absolute():
        agent = folder / agent
    name = _text(judge, "name", "'judge'", DEFAULT_JUDGE)
    return Judge(agent=agent, every=_count(judge.get("every"), WHOLE_EVERY), name=name)


def _stop(value: object) -> Stop:
    mapping = _mapping(value, "'stop'")
    _known(mapping, STOP_KEYS, "'stop'")
    turns = mapping.get("turns")
    if not isinstance(turns, int) or isinstance(turns, bool) or turns < 1:
        raise MootSpecError("'stop.turns' must be a whole number of turns, at least 1")
    phrase = mapping.get("phrase")
    if phrase is not None:
        phrase = _text(mapping, "phrase", "'stop'")
    minutes = mapping.get("minutes")
    if minutes is not None and (
        isinstance(minutes, bool)
        or not isinstance(minutes, int | float)
        or not 0 < minutes <= MOST_MINUTES  # NaN fails it too
    ):
        raise MootSpecError(
            f"'stop.minutes' must be a number of minutes above zero, up to {MOST_MINUTES:.0f}"
        )
    return Stop(turns=turns, phrase=phrase, minutes=None if minutes is None else float(minutes))


def _choice(mapping: Mapping[str, Any], key: str, allowed: tuple[str, ...], default: str) -> str:
    value = mapping.get(key, default)
    if value not in allowed:
        raise MootSpecError(f"{key!r} must be one of {', '.join(allowed)}")
    return str(value)


def parse_moot(data: object, *, path: Path | None = None) -> MootSpec:
    """Build a moot spec from parsed YAML. Raises `MootSpecError` for anything it can't use."""
    mapping = _mapping(data, "the moot")
    _known(mapping, KNOWN_KEYS, "the moot")
    folder = path.parent if path is not None else None
    participants_data = mapping.get("participants")
    if not isinstance(participants_data, list) or not participants_data:
        raise MootSpecError("'participants' must be a list with at least one participant")
    participants = tuple(_participant(p, i, folder) for i, p in enumerate(participants_data))
    pace = mapping.get("pace", 0)
    if isinstance(pace, bool) or not isinstance(pace, int | float) or pace < 0:
        raise MootSpecError("'pace' must be a number of seconds, zero or more")
    if "stop" not in mapping:
        raise MootSpecError("the moot needs 'stop', with at least 'turns'")
    order = _choice(mapping, "order", ORDERS, "round-robin")
    on_error = _choice(mapping, "on_error", ON_ERROR, "stop")
    if "failures_in_a_row" in mapping and on_error != "continue":
        raise MootSpecError("'failures_in_a_row' is for on_error: continue")
    cap = _count(mapping.get("failures_in_a_row", DEFAULT_FAILURES_IN_A_ROW), WHOLE_FAILURES)
    limit = _count(mapping.get("cut_actions_at", DEFAULT_CUT_ACTIONS_AT), WHOLE_CHARACTERS)
    roles = {role: _role(mapping, role) for role in ("president", "scribe")}
    shared = _shared(mapping, folder)
    if roles["scribe"] is not None and shared is None:
        raise MootSpecError("'scribe' keeps the shared folder, and this moot has none")
    draft = _draft(mapping, shared)
    judge = _judge(mapping, folder)
    if judge is not None and order == "open":
        raise MootSpecError(JUDGE_OPEN)
    blind = mapping.get("blind_first_round", False)
    if not isinstance(blind, bool):
        raise MootSpecError("'blind_first_round' must be true or false")
    return MootSpec(
        name=_text(mapping, "name", "the moot"),
        opening=_text(mapping, "opening", "the moot"),
        host=_text(mapping, "host", "the moot", DEFAULT_HOST),
        participants=participants,
        order="open" if order == "open" else "round-robin",
        pace=float(pace),
        stop=_stop(mapping["stop"]),
        on_error="continue" if on_error == "continue" else "stop",
        failures_in_a_row=cap,
        cut_actions_at=limit,
        path=path,
        shared=shared,
        president=roles["president"],
        scribe=roles["scribe"],
        draft=draft,
        judge=judge,
        blind_first_round=blind,
    )


def _role(mapping: Mapping[str, Any], role: str) -> str | None:
    """The seat named to a role, checked against the seats once their agents are loaded."""
    if role not in mapping:
        return None
    value = mapping[role]
    if not isinstance(value, str) or not value.strip():
        raise MootSpecError(f"{role!r} must name a seat")
    return value


def read_moot(path: str | Path) -> MootSpec:
    """Read a moot file."""
    file = Path(path)
    try:
        text = file.read_text(encoding="utf-8")
    except OSError as error:
        raise MootSpecError(f"can't read {file}: {error}") from error
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as error:
        raise MootSpecError(f"{file} isn't valid YAML: {error}") from error
    try:
        return parse_moot(data, path=file.resolve())
    except MootSpecError as error:
        raise MootSpecError(f"{file}: {error}") from error
