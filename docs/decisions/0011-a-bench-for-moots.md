# 0011: A Bench for Moots, With a Seat at the Page

Decided 2026-12-19. When a person can send was changed the same day by 0012.

## Decision

`agent-entmoot ui` serves the bench, a page on this machine that loads a moot or a transcript, runs
and stops the moot, and shows its turns. It's part of this package, on the standard library.

A person's seat is taken at the page. They can type at any time and send only on their turn. Their
agent's `options.wait` is how long they have to send; when it runs out the turn passes, and what
they typed stays in the box.

The server listens on 127.0.0.1. Every call needs the token the command prints and a local Host.

A moot can be stopped on request: `StopRequested`, raised by a participant's backend, `watch` or
`sleep`. The turn it's raised in isn't written, and the moot's spans close as no error.

## Why

- John's ask, 14 December: a way to try moots by hand without the command line. His word on the
  person's seat, 19 December: type at any time, send only on their turn, with a countdown to when
  the time to send runs out
- John's call, 19 December: the bench lives here, and the Pod Console reading a transcript live
  (Beads pc-8kt) stays a separate item. The bench tries one moot; the console looks across pods
- John's call, 19 December: a draft not sent in time is kept
- The person's seat is a backend of the bench's own, given to the agent in place of the terminal's.
  agent-commons' `human` backend reads a terminal, and the page has none
- Any page open in a browser can call a server on the same machine. Without the token, one could
  start a moot and spend its participants' usage
- Stopping by an exception from outside the loop marked the moot's spans as errors and lost their
  counts; the loop has its own way to stop (the review of PR #11)

## Consequences

- `wait` counts to the first line at the terminal and to Send at the page
- An agent's turn in progress can't be cut short: Stop waits for it
- The page's own script isn't tested in CI (`UNKNOWNS.md`, Beads pc-7nq)
