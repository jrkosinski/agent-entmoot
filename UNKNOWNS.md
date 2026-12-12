# Unknowns

What building this uncovered and didn't settle, by date. An entry leaves once a decision record or
a change answers it.

## 2026-12-13

- **A Claude Code turn is an empty span.** agent-commons' claude backend doesn't pass the trace on,
  so nothing Claude Code does in a turn shows inside it. Claude Code has OpenTelemetry of its own;
  whether it takes a parent span from its environment is untested

## 2026-12-12

- **Main isn't protected.** The rules in `CONTRIBUTING.md` are held by review until branch
  protection is switched on, which needs the first CI run so the check names exist
- **PyPI's trusted publisher isn't set up**, and agent-commons isn't on PyPI, so this package can't
  be published until it is: a PyPI package can't depend on a git commit
- **Turn orders.** Round-robin only. A moderator agent that picks the next speaker, and a free order
  on a cadence, are the two asked for
- **Actions in the transcript.** The record has room for them and the render shows them. The
  `claude` backend reports its tool calls, but no moot has granted a participant a tool yet
- **A pod's footer in the conversation.** A pod's answer ends with its sources and a line of turns,
  cost and seconds, and the other participants read it as part of the message. The first live moot
  (12 December, `three-voices` on Haiku) didn't seem to mind; a longer one might
- **What a transcript keeps.** It holds every message in full, a pod's answers from its records
  included. The skeptic in the first live moot asked who may read one and how long it lives; nothing
  here decides that, and the file goes where `--transcript` says
