# 0018: A Moot Has a Draft

Decided 2026-12-25.

## Decision

`draft` in the moot file names one file in the shared folder that holds the moot's current answer.
Each agent is shown its text at the start of its turn, after the shared folder's briefing, and asked
to end its message with `Draft: agree` or `Draft: disagree` and an `Answer:` line. Both are read
back from the text into the turn's record, `agreement` and `answer`, written only when given. The
lines stay in the text. The scribe is told the draft is theirs to keep. A moot with no `draft` is as
it was.

## Why

- John asked for it on 25 December (pc-8yna), from MALLM, a framework for debates among models,
  where every turn is feedback on a current draft or a better one, and its record keeps the
  argument, the answer and the agreement apart. A stop rule on consensus (pc-wrfb) needs a thing to
  agree on and a position it can count; moot-record can build a conversation's ideas from fields
  instead of reading every turn
- The scribe's files are the draft already, informally. Naming one gives every seat the same thing
  to answer to

## Consequences

- The position is read from the text, by its tag lines. A model that leaves them out gives no
  position, and one that quotes another seat's `Draft: agree` on a line of its own is read as
  agreeing. Asking for a structured reply would need every backend to return one; a pod's `ask`
  can't
- The draft's text goes in the agent's instructions each turn, cut at a length, as the shared
  folder's briefing does. It isn't something anyone said, and it isn't written to the transcript
- A seat is asked for a position only when it was shown the draft's text. One that isn't written
  yet, can't be read, or isn't UTF-8 text gets the ask for an answer alone
- A position is on the draft as it was shown at the start of the turn. A seat that changes the draft
  in its turn and agrees is agreeing with what it was shown; the turn's `shared` shows the change
- Off unless named. The scribe keeps several files, and guessing which is the draft would be wrong
  as often as right
