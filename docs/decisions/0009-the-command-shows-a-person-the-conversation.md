# 0009: The Command Shows a Person the Conversation

Decided 2026-12-15.

## Decision

A moot seats a person through agent-commons' `human` backend, with nothing of its own for them: a
person is a participant like any other, whose turns can fail and whose seat can be lost. The
command, which prints every turn as it's taken, loads a person's agent with `show: false` when
its standard output is the terminal, so the seat asks for the turn and the command shows the
conversation. It prints the opening as turn 0 once every seat's check has passed (`run`'s
`opened`), since a person who isn't shown the conversation by their seat would otherwise never see
it. With `--quiet`, or with standard output sent to a file or a pipe, the seat shows the person what
was said since they last spoke. Ctrl-C stops the moot with a line naming the transcript.

## Why

- John's ask, 14 December: a person could join the conversation (pc-3jn). The backend belongs in
  agent-commons, where any program that runs agents can seat a person; the moot needs only to show
  the conversation once
- The command's printing is live: each agent's turn appears as it's taken, and a person reading
  along sees the conversation build. A seat showing the same turns at the person's next ask would
  show each twice
- The opening wasn't printed before: it's in the moot file. A person at the terminal hasn't read
  the file, and it's what the first turns answer
- The person reads the printed turns only where they reach the terminal. With standard output in a
  file the person would see only their brief and the asks; through a pipe such as `tee`, the turns
  can come late. There the seat shows the conversation, even if `tee` shows it twice (the review of
  PR #8)
- The command's printing wins over a person's own `show`, since it's the command that knows it
  prints. A `show` that isn't true or false is left as it is, so `run` refuses it as `check` does
- A turn printed to the terminal a person reads could start a line that looks like another
  speaker's, or carry the terminal's own codes, so the command prints later lines indented and
  control characters taken out, as the `human` backend does. A line the terminal wraps isn't
  indented: an agent could pad its turn so that the wrap starts a forged line. Wrapping each turn
  to the terminal's width would close that, and would rewrap every turn

## Consequences

- A person's own turn is printed back once it's taken, with its number, as every turn is: the
  person sees what they typed twice, the second time as the conversation has it
- A pass is a turn with nothing said, printed as a pass, and the agents get it as an empty message.
  An agent's turn with nothing said but with actions is printed as saying nothing after them
- Ctrl-C is how a person ends the moot, so it ends it with a line, exit code 130, and the transcript
  kept to the last turn taken
- `check` and `run` refuse a moot with a person in it when there's no terminal, so CI can read the
  example but not run it
