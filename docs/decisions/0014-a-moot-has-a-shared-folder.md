# 0014: A Moot Has a Shared Folder

Decided 2026-12-23.

## Decision

A moot has one shared folder, `shared` in the moot file, `./shared` when it's left out and none when
it's `false`. Every agent is told of it at the start of its turn, in its instructions, with the
files in it and who last changed each. A pod seat that starts its own server is given it to write
in through `POD_WRITE_FOLDERS`. Each turn's record says which files changed while it was taken, and
the bench lists the folder and opens its files, drawing Markdown and Mermaid with scripts fetched
from jsDelivr, pinned and checked.

## Why

- John, 23 December: the agents in a conversation have no clear way to share materials, lists or
  diagrams; give them a space to write to. He agreed to this shape, a folder beside the moot file
  by default, the files changed on each turn, and the bench drawing them
- In Making Money the seats kept their plan by rewriting it in their turns, eight times between
  turns 57 and 173. One file changed in place says it once
- context-pods (PR #49) lets a pod write in folders its environment names. The moot can give that
  to every pod seat without anyone editing an agent file

## Consequences

- The briefing goes in the agent's instructions for the turn, not the conversation: it isn't
  something anyone said, and it isn't written to the transcript
- What changed is found by looking: it's right about the folder and approximate about who did it
- The folder is made only when a pod seat is given it. A moot of scripted agents leaves nothing
  behind
- The bench fetches scripts from outside for the first time. John chose the CDN over bundling them
  (about 3 MB) or showing text only; a file shows as text when they can't be had
