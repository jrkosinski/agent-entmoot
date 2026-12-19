# 0012: A Person Sends at Any Time

Decided 2026-12-19. It changes 0011, under which a person could send only on their turn.

## Decision

At the bench, a person's message can be sent at any time. Sent between their turns, it's queued.
When their turn comes, everything queued is posted as one message, a blank line between its parts,
and they aren't asked. With nothing queued they're asked as before, with their `options.wait`
counting down to Send, and what they send is their turn.

The queue belongs to the moot and the person. It waits out a Stop, and loading another moot and
coming back.

## Why

- John's word, 19 December, after using the bench in a live moot: a message should be enterable at
  any time and posted at his next turn, and three sent between turns go in as one
- A moot's order stays as it is: a person still takes one turn a round, and the agents see one
  message
- A turn with something queued doesn't wait: the person has already said it, and waiting out the
  clock would hold up the agents

## Consequences

- A person still writing when their turn comes, with something queued, has the queued part posted
  without the rest, which stays in the box
- The queue is in memory, and goes when the bench quits (`UNKNOWNS.md`)
