# Unknowns

What building this uncovered and didn't settle, by date. An entry leaves once a decision record or
a change answers it.

## 2026-12-26

- **Whether a blind first round changes where a moot ends.** It's built and tested on stand-ins; no
  live moot has run with it. `scripts/judge_compare.py` compares a judge with none, not this; a
  comparison of a blind round with a seen one would take the same shape
- **The bench doesn't mark a blind turn.** The record and the render do; the page shows the turn as
  any other
- **Stop still waits.** The bench now shows who Stop waits for and for how long, and the calls in
  progress still run to the end; a pod's ask can take minutes. Ending them at Stop, by ending the
  pod's or Claude Code's process, wasn't chosen. Driven in headless Chrome on stand-in agents that
  take four seconds a turn, round-robin and open, light and dark; not yet on a real pod
- **A judge helped, on a small sample.** `examples/judged`, three seats on Haiku (one told to
  wander) and a Haiku judge every three turns, run three times with the judge and three without,
  each unjudged run held to the seat turns of its judged pair, graded blind by Sonnet on how nearly
  the last round answers the question: the judged runs averaged 8.0 of 10 and the unjudged 6.7, the
  pairs 7 to 7, 8 to 7 and 9 to 6. The judge spoke once or twice a run, naming a side track (photo
  attachments, storing lines verbatim, a scalable flag) and the open point to settle. Six runs on
  one question and one cast is a sign, not a result; a longer moot, pods and a second grader haven't
  been tried. The wanderer wandered with a judge and without, as in the first live run on 25
  December; the others settled anyway
- **A judge's line takes a seat's turn.** Its lines count toward `stop.turns`, as the README says:
  with a 12-turn limit a judged run had 10 or 11 seat turns, and closed on another seat than an
  unjudged one would. The first comparison didn't hold the arms to the same seat turns, and it was
  the closing seat that differed most: every unjudged run ended on the wanderer's side thought, no
  judged run did, and twice the judge's last line asked the planner for the list its closing turn
  then gave. That gave 7.7 to 6.0. The comparison now holds each unjudged run to its judged pair's
  seat turns, which closes both on the same seat; the judge's last line before the close is the
  difference left, and it's the judge's to make
- **A judge on course can still speak.** In the first comparison the Haiku judge once wrote that the
  conversation was on course and what it was still settling, where it should have passed; the line
  went in as a turn. Its brief asks for the single word on course, and nothing holds it to that

## 2026-12-25

- **The judge in an open moot.** The open order's seats post on threads with no turn count to read
  after; a judge there would read on the clock or on a count of posts, and post on a thread of its
  own. Refused for now
- **The judge doesn't read the draft.** It's told the draft's name, and a Claude Code judge can't
  open the shared folder. It judges the conversation, and the draft only as the seats quote it
- **A pass costs a call and leaves no trace in the transcript,** unless it changed the shared folder.
  Its span says it kept quiet. A moot stopped between a pass and the next seat's turn reads again
  when it goes on

- **A Claude Code seat can't move the draft on.** In the first live run, on Haiku, both seats gave
  their position and answer every turn and both said they had no file tools to change the draft. It
  changes only through a pod seat, a seat whose tools reach the folder, or a person; otherwise
  positions pile up on a draft nobody edits
- **Agreement isn't checked against the answer.** A seat can say `Draft: agree` and give an answer
  that isn't the draft's. Nothing compares the two
- **Nothing counts the positions yet.** Who agrees is recorded per turn; a stop rule that reads it is
  pc-wrfb

## 2026-12-23

- **A round is counted, not recorded.** The transcript keeps turns, not rounds, and the bench works
  the round out from who has spoken. After a stretch in the open order, where seats don't take
  turns, the rounds it counts mean little
- **A switch is a new run.** The moot's span ends and a new one starts, linked to it, and the time
  limit counts from the switch. The page is drawn again from the transcript
- **A switch out of open waits for the slowest reply.** A pod writing a long answer holds the switch
  until it's done. Stop still drops it at once
- **Agents only pulse slowly.** The fast pulse is for typing, and an agent's reply comes back whole:
  the Claude Code backend doesn't stream it, and a pod's `ask` can't. Streaming replies is a Beads
  item of its own
- **The look is a first draft.** The default style is still to be settled. A name keeps its look
  only while the parts stay the same: adding a hair color moves every name's pick. Two names can
  come out alike
- **A person's typing pulses only on their own page.** A second page open on the bench doesn't see
  the box

- **Two copies of a pod asked at once can fail.** In the first live open moot, three seats on the
  personal-context pod asked at once and one failed with "Error executing tool ask", and two seats
  asked at once outside a moot failed the same way. Every concurrent ask after that worked, six of
  six. It looks like a start-up race in context-pods. Under `on_error: continue` the seat tries again
  after ten seconds at least
- **Who changed a shared file isn't known in an open moot.** A turn says what changed since the turn
  before. In the live run the scribe's names.md showed on the planner's and the critic's turns
- **Replies in progress when the moot ends are dropped,** with their usage spent. With three or four
  pods that can be several calls. Their changes to the shared folder are only an event on the
  moot's span
- **Second looks cost a call each.** A busy conversation can double a seat's calls. The limit on
  looks keeps a reply from chasing the conversation forever, and the reply then goes in with
  messages its writer never read
- **Tried live, briefly.** Three pod seats on Haiku agreed a name in six turns and 29 seconds: the
  president closed it, the scribe kept a table in names.md, and one turn was written having read
  only to the turn three before it. A pod's cost line made a `PASS` count as a turn until quiet was
  read past it

- **Changes are seen, not told.** A turn's `shared` comes from looking at the folder before the turn
  and after it. A file a person or another program changes during the turn is put down to the turn,
  and a file written and put back as it was isn't seen at all
- **Only pods are given the folder.** A pod reached over HTTP and a Claude Code seat are told where
  it is but not given it; whether they can write there is up to their own setup. A file server for
  Claude Code seats, as the Beads item had it, isn't built
- **The drawing comes from jsDelivr.** Offline, or if jsDelivr goes, a shared file shows as text. No
  image in a Markdown file shows: one from elsewhere is blocked, and the bench serves none from the
  folder
- **Tried live, briefly.** One pod turn on Haiku wrote a file in a shared folder outside the pod's
  repo and one inside it, each recorded as added; the page was driven in headless Chrome, light and
  dark, with the scripts blocked once. A real conversation hasn't used the folder yet

## 2026-12-21

- **The limit is known by its words.** A turn is waited out when its failure reads as Claude Code
  tells the usage limit ("You've hit your 5-hour limit · resets 11:20pm (Asia/Bangkok)"), and the
  reset time is read from the same words. A change to that wording turns the wait off, or makes it
  hourly, with no word about it. A weekly limit's wording hasn't been seen: a date or a weekday
  before the time is read, on a guess at its shape
- **A limit that comes back as an answer.** A pod whose own source hits the limit can still answer,
  saying the source didn't; that turn is written, and nothing is waited out
- **The wait, live.** Driven in headless Chrome on a stand-in backend that hit the limit once. A
  real moot hasn't yet been taken through a real reset

## 2026-12-19

- **The page isn't in CI.** The tests drive the bench through its calls and its event stream. The
  page itself was driven once, in headless Chrome with Playwright, on scripted agents and a person
  with a six-second wait: typing before the turn, Send only on it, the countdown, a pass when it ran
  out with the draft kept. A moot on real models through the page hasn't been tried
- **Stop waits for the turn in progress.** An agent's turn can't be cut short from outside, and a
  pod's can take minutes. Ctrl-C at the command waits for it too, but a terminal sends Ctrl-C to the
  agent's own process as well: a turn that breaks on it would be written as failed, and the order
  moves past that agent when the moot goes on. Not tried live
- **Two pages on one bench.** Both show the same events, and both can send for the same person;
  the first to send takes the turn, and what the other sends is queued for the next
- **The queue is in memory.** What a person has queued is lost when the bench quits, with no word
  about it, and a message can't be taken back once it's queued
- **One option, two clocks.** A person's `wait` counts to the first line at the terminal and to
  Send at the page. A moot written for one reads a little differently at the other

## 2026-12-17

- **The opening isn't in the transcript.** A resumed moot starts its conversation with the moot
  file's opening as it is now. An opening changed since rewrites the start of what the agents are
  given, and the transcript can't say what the first run asked. A turn 0 in the transcript would
  hold it, and change what reads it
- **Two runs of one moot at once.** Both append to one transcript, both numbering on from what was
  there when they began. Nothing locks it
- **A person who has walked away.** A turn that runs out on the wait is a pass, and passes never
  cost a seat, so a moot asks a person who has left at every turn of theirs and waits out the clock
  each time. Whether timed-out passes in a row should take the seat, as failures do, waits for a
  moot where the wait adds up
- **A pass by the clock looks like a chosen one.** Both print as a pass, are recorded as an empty
  turn, and reach the agents as an empty message: agent-commons' `Turn` doesn't say which it was

## 2026-12-15

- **A pass, live.** A person's pass reaches the agents as an empty message from them. The live run
  of `with-you` (15 December, one round on Haiku) took a typed turn; a pass, and what Claude Code
  makes of it, hasn't been tried live
- **A person's turn on the trace.** A person's turn is a span like any other, as long as they took
  to type. A trace of a moot with a person in it reads as slow turns that aren't the model's
- **A person loses "its" seat.** The transcript, the printed turn and the closing line say a seat
  lost is "its", written for agents
- **A wrapped line isn't indented.** An agent that pads a line to the terminal's width can make the
  wrap start a line that looks like another turn, in the command's printing and in what the `human`
  backend shows. Whether that's worth wrapping every turn to the terminal's width is open

## 2026-12-14

- **Claude Code's spans under a parent nobody sent.** With no provider of the moot's own, Claude
  Code's spans go under the turn's made-up span, which no collector receives. A collector shows them
  under a missing parent; the transcript's ids are what join them
- **A pod under Claude Code goes beside it.** A pod granted to a participant on Claude Code gets the
  turn's span, so its telemetry sits beside Claude Code's spans rather than under the tool call that
  asked it (agent-commons UNKNOWNS)

## 2026-12-12

- **PyPI's trusted publisher isn't set up**, and agent-commons isn't on PyPI (as `agents-commons`),
  so this package can't be published until it is: a PyPI package can't depend on a git commit
- **Turn orders.** Round-robin only. A moderator agent that picks the next speaker, and a free order
  on a cadence, are the two asked for
- **A pod's footer in the conversation.** A pod's answer ends with its sources and a line of turns,
  cost and seconds, and the other participants read it as part of the message. The first live moot
  (12 December, `three-voices` on Haiku) didn't seem to mind; a longer one might
- **What a transcript keeps.** It holds every message in full, a pod's answers from its records
  included; only an action's input and result are cut, to `cut_actions_at`. The skeptic in the first
  live moot asked who may read one and how long it lives; nothing here decides that, and the file
  goes where `--transcript` says
