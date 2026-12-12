# 0007: A Participant That Keeps Failing Loses Its Seat

Decided 2026-12-13.

## Decision

Under `on_error: continue`, a participant whose turns fail `failures_in_a_row` times running loses
its seat, and the moot goes on with the others in the same order. The moot stops when no one is
left. The count is per participant and starts again at a turn that works. Under `on_error: stop` the
first failure ends the moot, so the key is refused there.

## Why

- `continue` had no limit: a participant that failed every turn kept its seat to the end, and every
  one of its turns was a failed line in the transcript
- `continue` says the conversation matters more than any one voice in it. Stopping the moot at the
  cap would undo that; leaving the failing one out keeps it
- Gastown caps the same loop: a worker respawned three times is blocked and escalated, and the
  rest carry on; a piece of work whose dispatch fails three times running is left alone
  (`Gastown Read.md` in the project's notes, pc-12y). Three is the default here too

## Consequences

- The turn that costs a seat is marked in the transcript (`unseated`), on its span, and in the
  outcome, which lists who lost their seats in order
- A seat lost is lost for the rest of the moot. A participant that would have come back (a pod that
  restarted, a rate limit lifted) doesn't; a moot that wants it back sets a higher count
- A moot that ends because every seat is lost stops as `failures`, an error on the moot's span
