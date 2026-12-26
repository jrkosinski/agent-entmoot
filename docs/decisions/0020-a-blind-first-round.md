# 0020: A Blind First Round

Decided 2026-12-26.

## Decision

`blind_first_round: true` in the moot file has each agent answer the opening before it sees anyone
else's turn. A seat's turns are taken on the opening alone until it has answered, by any turn that
didn't fail, one with no text included; from then on it sees the whole transcript, as 0005 has it.
In round-robin that's each seat's first turn; in the open order, each seat's first reply, posted as
it stands with no second look. Each turn is written to the transcript as it's taken, and its record
says `blind: true`. A person's seat isn't blind. A blind turn is told there's a draft and asked for
its answer, and isn't shown the text. Off unless named.

## Why

- In round-robin the first seat sets the frame and the rest anchor on it: in pods-and-you the
  trader speaks first every time (pc-c9za)
- From MALLM, read on 25 December: every agent writes a first draft before anyone sees another's
  (`all_agents_generate_first_draft`)
- John chose the three open points on 26 December: turns written as they're taken, a person not
  blind, and the round known from the records

## Consequences

- Written as they're taken, the turns are on the bench and safe in the transcript as the round goes,
  and a crash mid-round keeps what was spent. A person at the bench or the terminal sees them as
  they come: blinding a person would mean holding turns back from the page
- The records say whether the round was blind. A moot gone on from mid-round keeps the rest of it
  blind, and one whose first round was taken in sight isn't blinded after, whatever the file says
  now. Only the agents' records count: a person's turn is never blind, and one alone says nothing
  of the round. An open-order seat whose last reply was blind goes on having read the opening alone
- A seat whose first turn failed is still blind on its next: it hasn't answered the opening yet
- In the open order a seat that keeps quiet on the opening has answered it, and sees the others
  next; held blind, it would be asked the opening again each time another seat posted. A pass
  writes nothing to the transcript, by design, so a moot gone on after one, or switched to the other
  order, asks that seat the opening once more, blind: one call, and the transcript stays the moot's
  only memory
- The judge reads everything and isn't blind; a blind seat doesn't see its line
- The shared folder isn't blinded. A seat is still told what's in it, and a pod that can read it can
  read what an earlier seat wrote there in the round
- A seat answers the opening blind whenever it first answers. One added to the moot file later,
  or reseated after losing its seat unheard, answers blind too, at whatever turn that is
- One blind answer each. Answering alone, then seeing everyone's answers at once, for several rounds
  (MALLM's collective refinement) could come later on the same setting
