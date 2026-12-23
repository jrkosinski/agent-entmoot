# 0015: An Open Order, a President and a Scribe

Decided 2026-12-23.

## Decision

A moot can be open (`order: open`): every seat replies at once, and each reply goes into the
transcript as soon as it's done. A seat replies again once someone else has posted, and keeps quiet
with `PASS`, which isn't written. A reply that others crossed gets a second look before it goes in,
up to a limit, and each turn keeps how far its writer had read. A person's message comes in from
the bench the moment it's sent. Round-robin stays the default and works as before.

Either order can name a president, who keeps the conversation orderly and alone ends it at the
phrase, and a scribe, who keeps the record in the shared folder. A run can stop at `stop.minutes`.

## Why

- John, 23 December: a livelier style beside round-robin. Everyone replies at once, a reply goes in
  when it's done, and anyone may sit back and read. By custom one seat is president and one scribe
- John again: a seat thinking while others post should see what came in, and may drop what it was
  going to say if someone else has said it. A model call can't take new input partway through, which
  makes the second look the way to see it
- He accepted that seats thinking at once use his usage limit faster

## Consequences

- A call in progress is never cut short. Cutting one would spend its work and could keep a slow seat
  from ever posting; a reply in progress when the moot ends is dropped instead
- A waiting seat makes no call, and with no person in the moot a round of quiet ends it. Without
  that a conversation of polite seats would idle forever
- With seats writing at once, who changed a shared file can't be told. A turn's `shared` says what
  changed since the turn before, and the briefing names only the turn
- Each seat's calls run in a thread; one writer, under one lock, numbers and writes the turns
- A person's seat in an open moot is the bench's alone: the terminal has no way to type while the
  seats talk
