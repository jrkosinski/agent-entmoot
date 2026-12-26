"""The transcript: one JSON object a line, one line a turn, and a Markdown render of it.

Unlike a telemetry log, the transcript holds the text: that's its purpose. An action's input and
result have each piece of text cut to the moot's `cut_actions_at`, since a tool can return a whole
file. Its trace
fields use OpenTelemetry's names (`trace.id`, `span.id`, `gen_ai.usage.input_tokens`), so a reader
that joins it to a pod's telemetry by trace id can.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

FORMAT = 1


@dataclass(frozen=True)
class Record:
    """One turn, as the transcript keeps it."""

    moot: str
    turn: int
    at: str
    speaker: str
    text: str
    ok: bool = True
    error: str | None = None
    actions: tuple[dict[str, Any], ...] = ()
    model: str | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    trace_id: str = ""
    span_id: str = ""
    format: int = field(default=FORMAT)
    unseated: bool = False  # a failed turn that cost the speaker its seat
    shared: tuple[dict[str, str], ...] = ()  # what the turn changed in the shared folder; in an
    # open moot, what changed there since the turn before
    read: int | None = None  # in an open moot, the last turn its writer had read
    agreement: bool | None = None  # with a draft, whether the turn said it agrees with it
    answer: str | None = None  # with a draft, the turn's own answer, in a line
    judge: bool = False  # a turn of the judge's: a line steering the moot back, or a failed read
    blind: bool = False  # in a blind first round, a turn taken on the opening alone

    def to_json(self) -> str:
        """The record as one JSON line, under OpenTelemetry's field names where it has them."""
        data = asdict(self)
        data["actions"] = list(data["actions"])
        for said_only_when_true in ("unseated", "judge", "blind"):  # of the turn that cost a
            if not data[said_only_when_true]:  # seat, of the judge's, and of a blind one
                del data[said_only_when_true]
        if data["shared"]:  # said only of a turn that changed the shared folder
            data["shared"] = list(data["shared"])
        else:
            del data["shared"]
        for said_only_when_given in ("read", "agreement", "answer"):
            if data[said_only_when_given] is None:
                del data[said_only_when_given]
        for own, otel in FIELD_NAMES.items():
            data[otel] = data.pop(own)
        return json.dumps(data, ensure_ascii=False, sort_keys=True)

    @classmethod
    def from_json(cls, line: str) -> Record:
        """A record from one JSON line."""
        data = json.loads(line)
        for own, otel in FIELD_NAMES.items():
            if otel in data:
                data[own] = data.pop(otel)
        data["actions"] = tuple(data.get("actions", ()))
        data["shared"] = tuple(data.get("shared", ()))
        return cls(**data)


def cut(value: Any, limit: int) -> Any:
    """A value as the transcript keeps it: each piece of text in it cut to `limit` characters."""
    return _cut(value, limit, [])


def kept(action: Mapping[str, Any], limit: int) -> dict[str, Any]:
    """An action as the transcript keeps it, its input and result cut, and `cut` set if they were.

    A piece of text longer than the limit keeps its first `limit` characters, with its length after
    them. Every key stays, numbers, booleans and null stay as they are, and what JSON can't hold
    (bytes, a date) is kept as its repr, so the transcript can always write it.
    """
    cuts: list[int] = []
    out = {**action, "input": _cut(action["input"], limit, cuts)}
    out["output"] = _cut(action["output"], limit, cuts)
    if cuts:
        out["cut"] = True
    return out


def _cut(value: Any, limit: int, cuts: list[int]) -> Any:
    if value is None or isinstance(value, bool | int | float):
        return value
    if isinstance(value, Mapping):
        return {str(k): _cut(v, limit, cuts) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_cut(v, limit, cuts) for v in value]
    text = value if isinstance(value, str) else repr(value)
    if len(text) <= limit:
        return text
    cuts.append(len(text))
    return f"{text[:limit]}… [{len(text)} characters, cut]"


FIELD_NAMES = {
    "trace_id": "trace.id",
    "span_id": "span.id",
    "input_tokens": "gen_ai.usage.input_tokens",
    "output_tokens": "gen_ai.usage.output_tokens",
    "model": "gen_ai.request.model",
}


class Transcript:
    """A JSONL file the scheduler appends to and a reader reads back."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def ready(self) -> None:
        """Make sure it can be written before any turn is spent on it: OSError if it can't."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8"):
            pass

    def append(self, record: Record) -> None:
        """Add one turn, flushed before returning."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as file:
            file.write(record.to_json() + "\n")
            file.flush()

    def __iter__(self) -> Iterator[Record]:
        """The turns, in order. A missing file is an empty transcript."""
        if not self.path.exists():
            return iter(())
        with self.path.open(encoding="utf-8") as file:
            return iter([Record.from_json(line) for line in file if line.strip()])


def _stands(t: Record) -> str | None:
    """Where a turn stands on the draft and its answer, as the render says it; None for neither."""
    said = []
    if t.agreement is not None:
        said.append(f"On the draft: {'agrees' if t.agreement else 'disagrees'}.")
    if t.answer:
        said.append(f"Answer: {t.answer}")
    return " ".join(said) or None


def render(records: Iterable[Record]) -> str:
    """The transcript as Markdown: a heading per turn, and a tally at the end."""
    turns = list(records)
    if not turns:
        return "# Transcript\n\nNo turns.\n"
    name = turns[0].moot
    out = [f"# {name}", ""]
    speakers = Counter(t.speaker for t in turns)
    out.append("Speakers: " + ", ".join(f"{s} ({n})" for s, n in speakers.most_common()))
    out.append("")
    for t in turns:
        marks = [*(["judge"] if t.judge else []), *(["blind"] if t.blind else [])]
        out.append(f"## {t.turn}. {t.speaker}{''.join(f' ({m})' for m in marks)}")
        out.append("")
        about = [t.at, *([t.model] if t.model else [])]
        if t.read is not None:
            about.append(f"read to turn {t.read}")
        out.append(f"*{', '.join(about)}*")
        out.append("")
        if not t.ok:
            out.append(f"Failed: {t.error}")
            if t.unseated:
                out.extend(["", f"{t.speaker} loses its seat."])
        else:  # quoted, so no line of a reply can pass for a turn's heading or the tally's rule
            out.extend(f"> {line}".rstrip() for line in t.text.splitlines() or [""])
        for action in t.actions:
            status = "" if action.get("ok", True) else " (failed)"
            out.append("")
            out.append(
                f"- Action `{action.get('tool')}`{status}: "
                f"{json.dumps(action.get('input'), ensure_ascii=False)} "
                f"→ {json.dumps(action.get('output'), ensure_ascii=False)}"
            )
        if t.shared:
            files = ", ".join(f"`{c.get('file')}` {c.get('change')}" for c in t.shared)
            out.extend(["", f"- Shared folder: {files}"])
        stands = _stands(t)
        if stands:
            out.extend(["", f"- {stands}"])
        out.append("")
    tokens = sum(t.input_tokens + t.output_tokens for t in turns)
    failed = sum(1 for t in turns if not t.ok)
    out.append("---")
    out.append("")
    out.append(f"{len(turns)} turns, {failed} failed, {tokens} tokens.")
    out.append("")
    return "\n".join(out)
