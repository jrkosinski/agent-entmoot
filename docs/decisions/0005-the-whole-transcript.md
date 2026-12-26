# 0005: Every Participant Sees the Whole Transcript

Decided 2026-12-12, John's call.

## Decision

Each turn, the participant whose turn it is gets every message so far, the opening included. No
window, no summary.

A blind first round (0020) is the one exception: there an agent's turns are on the opening alone
until it has said something.

## Why

- The conversations are short for now: ten turns for the first milestone
- What a backend does with the conversation is the backend's, and every agent-commons backend takes
  the whole of it; a window would be the moot's to apply before the call, so adding one later
  changes nothing below it
- A window raises questions of its own (per moot or per participant, by turns or by tokens, with
  the opening kept or not) that no conversation has needed answered yet

## Consequences

- The first live moot (12 December, `three-voices` on Haiku) measured it: a Claude Code
  participant's input grew from about a thousand tokens on the first turn to about 2,700 on the
  tenth, some 260 a turn, and the ten turns came to 15,351 tokens in all
- A long moot pays for its length on every turn. A window, per moot or per participant, is the
  likely answer when one gets long, as an option on the moot spec
