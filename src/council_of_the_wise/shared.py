"""The shared folder: where a moot's seats keep what they build together.

A conversation can only say things. Lists, plans, tables and diagrams that several seats work on
are better kept as files, edited in place, than rewritten in turn after turn. The moot names one
folder (`shared:`, beside the moot file when left out). Each agent is told where it is and what's
in it at the start of its turn, after its own instructions; a pod seat is given it to write in,
through `POD_WRITE_FOLDERS`; and each turn's record says which files changed while it was taken.

What changed is seen by looking, not told by the agent: the folder's files before the turn and
after it. A file someone else changes during the turn (a person at the bench, say) is put down to
the turn too.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path
from types import MappingProxyType

from agent_commons import Agent, agent_from

WRITE_FOLDERS = "POD_WRITE_FOLDERS"  # where a pod server lets its agent write (context-pods)
POD = "pod"
PERSON = "human"
LISTED = 50  # files named in a briefing; the rest are counted

Files = dict[str, tuple[int, int]]  # a file's path in the folder: its modified time and size
Change = dict[str, str]  # {"file": ..., "change": "added" | "changed" | "removed"}


def files_in(folder: Path) -> Files:
    """The folder's files, by their paths inside it, with when each was last written and its size.

    Hidden files and folders (a name beginning with a dot) are left out, and links aren't followed:
    a link could show the seats, or the bench, what's outside the folder. A folder that isn't there,
    or can't be read, has no files, and a file that goes while it's looked at, or can't be, is left
    out: a turn already taken is never lost to a look at the folder.
    """
    found: Files = {}
    try:
        if not folder.is_dir():
            return found
        walked = os.walk(folder)  # a folder in it that can't be read is passed over
    except OSError:
        return found
    for top, folders, names in walked:
        folders[:] = sorted(f for f in folders if not f.startswith("."))
        for name in names:
            path = Path(top) / name
            try:
                if name.startswith(".") or path.is_symlink() or not path.is_file():
                    continue
                seen = path.stat()
            except OSError:  # gone since the walk, or not ours to read
                continue
            found[path.relative_to(folder).as_posix()] = (seen.st_mtime_ns, seen.st_size)
    return found


def changes(before: Files, after: Files) -> tuple[Change, ...]:
    """What happened to the folder between two looks at it, file by file, in the files' order."""
    out: list[Change] = []
    for file in sorted(before.keys() | after.keys()):
        if file not in after:
            out.append({"file": file, "change": "removed"})
        elif file not in before:
            out.append({"file": file, "change": "added"})
        elif before[file] != after[file]:
            out.append({"file": file, "change": "changed"})
    return tuple(out)


def briefing(folder: Path, last: Mapping[str, tuple[str, int]], *, who: bool = True) -> str:
    """What an agent is told of the folder at the start of its turn.

    `last` says who last changed each file, and at which turn, as far as the transcript knows.
    Without `who`, only the turn: in an open moot, the turn that first showed the change.
    """
    files = sorted(files_in(folder))
    lines = [
        f"The shared folder: {folder}",
        "Everyone in this conversation can see it. Keep what the others should see or build on"
        " there: lists, plans, tables, diagrams (Mermaid, in Markdown). Change a file that's"
        " there before starting another, and say in your message which files you wrote. Whether"
        " you can read or write in it depends on your tools.",
    ]
    if not files:
        lines.append("It's empty so far.")
        return "\n".join(lines)
    lines.append("Its files now:")
    for file in files[:LISTED]:
        if file in last:
            speaker, turn = last[file]
            by = f"by {speaker} at turn {turn}" if who else f"by turn {turn}"
            lines.append(f"- {file}, last changed {by}")
        else:
            lines.append(f"- {file}")
    if len(files) > LISTED:
        lines.append(f"- and {len(files) - LISTED} more")
    return "\n".join(lines)


def briefed(agent: Agent, said: str) -> Agent:
    """The agent with the briefing after its own instructions, for one turn; a person isn't."""
    if agent.spec.backend == PERSON:
        return agent
    spec = replace(agent.spec, instructions=f"{agent.spec.instructions}\n\n{said}")
    return agent_from(spec, using=agent.backend)


def writes_in(agent: Agent, folder: Path) -> Agent:
    """A pod seat that starts its own server, given the folder to write in; any other as it is.

    The folder is added to the seat's own `POD_WRITE_FOLDERS`, if it names any. A pod reached over
    HTTP (`url:`) runs with its own environment, which this can't reach. An `env` that isn't a
    mapping is left as written, for the pod backend to refuse.
    """
    options = agent.spec.options
    if agent.spec.backend != POD or "pod" not in options:
        return agent
    written = options.get("env") or {}
    if not isinstance(written, Mapping):
        return agent
    env = dict(written)
    named = [f for f in str(env.get(WRITE_FOLDERS, "")).split(os.pathsep) if f.strip()]
    if str(folder) in named:
        return agent
    env[WRITE_FOLDERS] = os.pathsep.join([*named, str(folder)])
    given = MappingProxyType({**options, "env": env})
    return agent_from(replace(agent.spec, options=given), using=agent.backend)


def last_changed(
    records: list[tuple[str, int, tuple[Change, ...]]],
    known: Mapping[str, tuple[str, int]] | None = None,
) -> dict[str, tuple[str, int]]:
    """Who last changed each file still there, on top of what's `known` already.

    `records` are (speaker, turn, changes), in turn order.
    """
    last: dict[str, tuple[str, int]] = dict(known or {})
    for speaker, turn, changed in records:
        for change in changed:
            if change.get("change") == "removed":
                last.pop(change.get("file", ""), None)
            else:
                last[change.get("file", "")] = (speaker, turn)
    return last
