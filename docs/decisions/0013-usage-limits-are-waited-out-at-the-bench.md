# 0013: Usage Limits Are Waited Out at the Bench

Decided 2026-12-21.

## Decision

The bench has a Wait Out Usage Limits box, off until it's ticked. With it ticked, an agent's turn
that fails on Claude's usage limit isn't written: the bench waits until the reset time the limit
gives, plus a margin, or an hour when it gives none, and takes the same turn again. Stop ends the
wait; unticking the box ends it with the turn failed as before.

It lives in the bench's wrapper around each agent's backend. The scheduler, the moot file and `run`
at the terminal don't change.

## Why

- John's word, 21 December: after hitting the 5-hour limit, retry at the time it gives, or every
  hour; optional, set by a box at the bench, a feature of the bench alone
- A moot on `on_error: continue` went on through the limit on 17 December, writing failed turns
  and spending its turn limit on them until every seat was lost. Waiting keeps the turns for when
  they can be taken
- The wrapper already sees each turn before the scheduler does. A retry there is the same turn
  taking longer, and the transcript, the order and the turn count stay as they were

## Consequences

- The limit is told from other failures by its wording, and its reset time read from it
  (`UNKNOWNS.md`)
- The bench holds the box, not the page: every page on it shows the same, and it's off again when
  the bench starts
- The wait is read against the clock, checked each minute, so a machine that sleeps through the
  reset takes the turn when it wakes
