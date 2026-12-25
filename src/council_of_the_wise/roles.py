"""The president and the scribe: what each is told of its job, and whose phrase ends a moot."""

from __future__ import annotations

from .spec import MootSpec


def note(spec: MootSpec, name: str) -> str | None:
    """What the seat named `name` is told of its roles, after its own instructions, or None."""
    said = []
    if name == spec.president:
        closing = (
            f" When the conversation has reached its end, say {spec.stop.phrase} to close it;"
            " only you can."
            if spec.stop.phrase
            else ""
        )
        said.append(
            "You're the president of this conversation. Keep it orderly: on its question, moving,"
            " and out of circles. Call on someone by name when the conversation needs them, and"
            f" cut a side track short.{closing}"
        )
    if name == spec.scribe:
        said.append(
            "You're the scribe of this conversation. Keep its record in the shared folder: what's"
            " been decided, what's still open, who's doing what, and the lists, tables and diagrams"
            " as they come up. The others can write there too. Say in your message which files you"
            " changed."
        )
    return "\n\n".join(said) or None


def closes(spec: MootSpec, speaker: str, text: str) -> bool:
    """Whether a turn's text ends the moot: its phrase, said by the president if it has one."""
    if not spec.stop.phrase or spec.stop.phrase not in text:
        return False
    return spec.president is None or speaker == spec.president
