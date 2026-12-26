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

_MARK = r"[\s*_`>#-]*"  # Markdown a model puts around a tag: **Draft:**, > Draft:, - Draft:
_STANDS = re.compile(rf"^{_MARK}draft{_MARK}:{_MARK}(?:i\s+)?(dis)?agree(?:s|d)?\b", re.IGNORECASE)
_ANSWER = re.compile(rf"^{_MARK}answer[\s*_]*:[\s*_]*(.*?)[\s*_]*$", re.IGNORECASE)
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")  # all but tab and newline
_BLOCK = re.compile(r"<(/?draft)", re.IGNORECASE)  # the draft's own tags, inside its text

BLIND = (
    "It isn't shown to you until you've answered the opening on your own. Leave it as it is this"
    " turn."
)
ASKED = (
    'End your message with two lines: "Draft: agree" or "Draft: disagree", for where you stand on'
    ' the draft as it is now, and "Answer: " with your own answer to the question in one line.'
    " If you keep quiet, leave them out."
)
ASKED_ANSWER = (
    'End your message with a line, "Answer: " with your own answer to the question in one line.'
    " If you keep quiet, leave it out."
)


def name_of(draft: Path, folder: Path) -> str:
    """The draft's path inside the shared folder, as the seats are told it."""
    return draft.relative_to(folder).as_posix()


def _text(draft: Path, folder: Path) -> str | None:
    """The draft's text, fit to show; None when it can't be read or isn't text.

    A link isn't followed: it could lead out. A NUL means it isn't UTF-8 text (UTF-16, say, or a
    binary), and an agent's instructions can't hold one: a backend that passes them as an argument
    fails. Other control characters are taken out.
    """
    try:
        if draft.is_symlink() or not draft.is_file():
            return None
        if not draft.resolve().is_relative_to(folder.resolve()):  # a linked folder on the way
            return None
        text = draft.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    if "\x00" in text:
        return None
    return _CONTROL.sub("", text)


def _written(draft: Path) -> bool | None:
    """Whether there's anything at the draft's path; None when it can't be looked at."""
    try:
        return draft.exists() or draft.is_symlink()
    except OSError:
        return None


def briefing(draft: Path, folder: Path, *, blind: bool = False) -> str:
    """What an agent is told of the draft at the start of its turn; a blind turn isn't shown it."""
    moves = BLIND if blind else "Change it when the conversation moves it on."
    lines = [
        f"The draft: {draft}",
        f"It's {name_of(draft, folder)} in the shared folder, and holds this conversation's"
        f" current answer. {moves}",
    ]
    text = None
    if not blind:  # a blind turn isn't told even whether it's written: that says someone answered
        written = _written(draft)
        text = _text(draft, folder) if written else None
        if written is False:
            lines.append("It hasn't been written yet.")
        elif text is None:
            lines.append("It can't be read from here.")
        else:
            if len(text) > SHOWN:
                lines.append(f"Here are its first {SHOWN} characters of {len(text)}:")
                text = text[:SHOWN]
            else:
                lines.append("Here it is:")
            shown = _BLOCK.sub(r"&lt;\1", text.rstrip("\n"))
            lines.append(f"<draft>\n{shown}\n</draft>")
    lines.append(ASKED if text is not None else ASKED_ANSWER)  # no position on what wasn't shown
    return "\n".join(lines)


def position(text: str) -> tuple[bool | None, str | None]:
    """Where a turn stands on the draft, and its answer, from its tag lines; the last of each."""
    agreement: bool | None = None
    answer: str | None = None
    for line in text.splitlines():
        stands = _STANDS.match(line)
        if stands:
            agreement = stands.group(1) is None
            continue
        said = _ANSWER.match(line)
        if said:
            answer = said.group(1) or None
    return agreement, answer


def is_tag(line: str) -> bool:
    """Whether a line is one of the two the draft asks for."""
    return bool(_STANDS.match(line) or _ANSWER.match(line))
