# 0010: A Moot Goes On From Its Transcript

Decided 2026-12-17.

## Decision

A run whose transcript already holds turns of the moot goes on from them. The conversation is the
moot file's opening and every turn the transcript holds; the turns are numbered on from its last,
and the turn limit counts them all. The transcript's default place is beside the moot file, named
for the moot. Starting over is moving or removing the transcript.

The moot is the moot file as it is now. A participant added since takes their place in the order;
one removed stays in the conversation as it was; the next turn goes to whoever follows the last
speaker still in the moot, except that a moot stopped at a failed turn gives that turn back to
whoever failed it. Every seat is open again. A moot that ended at its phrase stays ended. A
transcript of another moot or of more than one conversation, one that can't be read back, and one
that can't be written are refused before any turn.

## Why

- John's ask, 17 December, while running a moot of two pods and himself: stop it with Ctrl-C, come
  back later, and have it pick up where it left off; a moot resumes unless its transcript can't be
  found, and a fresh start is the deliberate act of moving or removing it
- The transcript already has every finished turn on disk, flushed as it's written, with the speaker
  and the text: enough to rebuild the conversation without a store of its own. DBOS (Beads pc-40c)
  would add recovery inside a turn, on Postgres
- The default place had been `<name>.jsonl` in the current directory, and run from anywhere else, a
  moot would miss its transcript and start over without a word. Beside the moot file, the place
  follows from the moot file alone
- John's word, 17 December: a moot changed since can go on in its new form. The conversation is only
  messages by speaker name, so a new participant reads everything said before them, and a removed
  one's turns stay what they were
- Seats lost to failures open again: the failures were that run's, and a person back at the
  terminal or a pod brought back up should have their turn. A seat that keeps failing loses it
  again after `failures_in_a_row`. For the same reason, a moot that `on_error: stop` ended at a
  failed turn gives that turn back to whoever failed it; under `continue` a failure was one turn of
  the conversation, and the order had moved on (the review of PR #10)
- The transcript is read back strictly: a line of the wrong kinds, the turns of another moot, or
  turns numbered from 1 again (several conversations, as runs wrote them before this) are refused,
  since going on from them would hand the agents a conversation that never happened. A last line
  cut short is refused with how to go on; the program doesn't edit what was written (the review of
  PR #10)
- A moot's folder that can't be written is found before the first turn is spent, at the check and
  at the start of the run (the review of PR #10)
- The moot's `name` names its conversation: two moot files in one folder with one name share a
  transcript. Telling them apart would take the moot file's path in the transcript; the README says
  to give each moot its own name (the review of PR #10)
- A flag to start fresh was considered and left out: it would be a second way to lose a transcript
  by accident
- John's call, 17 December: on a resume the command shows the opening and the last round, one turn
  per participant; the earlier turns are in the transcript, and the line saying where it resumed
  names it
- Each run is a trace of its own, as each run is a process of its own. The resumed moot's span says
  the turn it resumed after, with a link to the last turn's span, so a reader can go from one trace
  to the one before. Its turns and failures are that run's

## Consequences

- The opening isn't in the transcript: a resumed conversation starts with the moot file's opening
  as it is now, changed or not
- Two runs of one moot at once write to one transcript, with nothing to stop them
- A turn cut short by Ctrl-C isn't written, and is taken again when the moot goes on
