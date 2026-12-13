"""The transcript: one JSON object a line, one line a turn, and a Markdown render of it.

Unlike a telemetry log, the transcript holds the text: that's its purpose. An action's input and
result are cut to the moot's `cut_actions_at`, since a tool can return a whole file. Its trace
fields use OpenTelemetry's names (`trace.id`, `span.id`, `gen_ai.usage.input_tokens`), so a reader
that joins it to a pod's telemetry by trace id can.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Iterable, Iterator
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

    def to_json(self) -> str:
        """The record as one JSON line, under OpenTelemetry's field names where it has them."""
        data = asdict(self)
        data["actions"] = list(data["actions"])
        if not data["unseated"]:  # said only of the turn that cost a seat
            del data["unseated"]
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
        return cls(**data)


def cut(value: Any, limit: int) -> Any:
    """A value as the transcript keeps it: whole when its text fits in `limit` characters.

    Text that doesn't fit is cut to its first `limit` characters, with its length after it; any
    other value is cut as its JSON.
    """
    if value is None:
        return None
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    if len(text) <= limit:
        return value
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
        out.append(f"## {t.turn}. {t.speaker}")
        out.append("")
        out.append(f"*{t.at}, {t.model}*" if t.model else f"*{t.at}*")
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
        out.append("")
    tokens = sum(t.input_tokens + t.output_tokens for t in turns)
    failed = sum(1 for t in turns if not t.ok)
    out.append("---")
    out.append("")
    out.append(f"{len(turns)} turns, {failed} failed, {tokens} tokens.")
    out.append("")
    return "\n".join(out)
