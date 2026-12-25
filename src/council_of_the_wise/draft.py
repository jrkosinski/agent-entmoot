"""The draft: one file in the shared folder that holds the moot's current answer.

A conversation that's working something out needs a thing to agree on, and the last message isn't
one. `draft:` in the moot file names a file in the shared folder for it. Each agent is told the
draft's text at the start of its turn, after the folder's briefing, and asked to end its message
with where it stands on it and its own answer in a line:

    Draft: agree
    Answer: sell the install

Those two lines are read back into the turn's record, `agreement` and `answer`, so a reader (or a
stop rule) can see who stands where without reading every turn. The lines stay in the text: the
transcript is what was said. A turn that gives neither has neither, and a person is asked nothing,
though what they type is read the same way.
"""

from __future__ import annotations

import re
from pathlib import Path

SHOWN = 8000  # characters of the draft a seat is shown each turn; the file has the rest

_MARKS = re.compile(r"[*_`>#]")  # Markdown a model puts around a tag: **Draft:**, > Draft:
_STANDS = re.compile(r"^-?\s*draft\s*:\s*(?:i\s+)?(dis)?agree(?:s|d)?\b", re.IGNORECASE)
_ANSWER = re.compile(r"^-?\s*answer\s*:\s*(.*?)\s*$", re.IGNORECASE)

ASKED = (
    'End your message with two lines: "Draft: agree" or "Draft: disagree", for where you stand on'
    ' the draft as it is now, and "Answer: " with your own answer to the question in one line.'
)


def name_of(draft: Path, folder: Path) -> str:
    """The draft's path inside the shared folder, as the seats are told it."""
    return draft.relative_to(folder).as_posix()


def _text(draft: Path, folder: Path) -> str | None:
    """The draft's text; None when it can't be read. A link isn't followed: it could lead out."""
    try:
        if draft.is_symlink() or not draft.is_file():
            return None
        if not draft.resolve().is_relative_to(folder.resolve()):  # a linked folder on the way
            return None
        return draft.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def briefing(draft: Path, folder: Path) -> str:
    """What an agent is told of the draft at the start of its turn."""
    lines = [
        f"The draft: {draft}",
        f"It's {name_of(draft, folder)} in the shared folder, and holds this conversation's"
        " current answer. Change it when the conversation moves it on.",
    ]
    if not draft.exists() and not draft.is_symlink():
        lines.append("It hasn't been written yet.")
    else:
        text = _text(draft, folder)
        if text is None:
            lines.append("It can't be read from here.")
        else:
            if len(text) > SHOWN:
                lines.append(f"Here are its first {SHOWN} characters of {len(text)}:")
                text = text[:SHOWN]
            else:
                lines.append("Here it is:")
            lines.append(f"<draft>\n{text.rstrip(chr(10))}\n</draft>")
    lines.append(ASKED)
    return "\n".join(lines)


def position(text: str) -> tuple[bool | None, str | None]:
    """Where a turn stands on the draft, and its answer, from its tag lines; the last of each."""
    agreement: bool | None = None
    answer: str | None = None
    for line in text.splitlines():
        plain = _MARKS.sub("", line).strip()
        stands = _STANDS.match(plain)
        if stands:
            agreement = stands.group(1) is None
            continue
        said = _ANSWER.match(plain)
        if said:
            answer = said.group(1) or None
    return agreement, answer
