# Council of the Wise

[![CI](https://github.com/jrkosinski/council-of-the-wise/actions/workflows/ci.yml/badge.svg)](https://github.com/jrkosinski/council-of-the-wise/actions/workflows/ci.yml)

Agents in conversation at a set pace, with a transcript of what each said and did.

The Council of the Wise is Tolkien's name for the White Council, which met a few times an age and
took a century to act. This one meets when you say, and the pace is yours to set. You name the participants (each an
[agent-commons](https://github.com/jrkosinski/agent-commons) spec: a prompt and a model, a
context pod, anything with a backend), who speaks when, how fast, and when it stops.
The scheduler turns them, hands each the conversation so far, and writes every turn to a JSONL
transcript that renders as Markdown.

The examples are in the repo and don't come with the package:

```sh
pip install council-of-the-wise
git clone https://github.com/jrkosinski/council-of-the-wise && cd council-of-the-wise
council run examples/hello/moot.yaml
council render examples/hello/hello.jsonl
```

```
[0] host: Say hello, in your own way, and keep it to a sentence.
[1] greeter: Hello, everyone.
[2] skeptic: Hello is a claim. Do you have a source?
[3] bard: Hello, said the morning to the moss.
...
[7] greeter: Good talking to you all. Goodbye.
7 turns, 0 failed, stopped by phrase; transcript examples/hello/hello.jsonl
```

## Status

The moot spec, the scheduler (round-robin, or open with every seat replying at once), the transcript
and its render work, with a command line.
Participants run on any agent-commons backend: scripted, headless Claude Code (`claude`),
pydantic-ai, a context pod (`pod`), or a person at the terminal (`human`). `council ui`
serves the bench, a page for running moots and taking a person's seat.

The examples, by what they need:

| Example | Needs | What it shows |
|---|---|---|
| `examples/hello` | Nothing: it runs offline | Three scripted agents in turn, stopped by a phrase |
| `examples/with-you` | Claude Code logged in, and a terminal | You at the terminal beside two agents on Claude Code |
| `examples/judged` | Claude Code logged in | Three seats on Haiku, one told to wander, and a judge reading every three turns |
| `examples/three-voices` | Claude Code logged in, and a context pod of your own | Two agents on Claude Code and a pod as the third seat, ten turns |
| `examples/the-records` | Claude Code logged in, context-pods' `pod-server` on the PATH, and a pod of your own | An agent granted a pod as an MCP server by the moot, its calls recorded as the turn's actions |

The last two need a context pod, which comes from
[context-pods](https://github.com/jrkosinski/context-pods). It isn't public yet; until it is, those
two run only where you already have a pod. Name yours in `agents/archivist.yaml` for three-voices
and in `moot.yaml` for the-records. `check` doesn't start the-records' pod, and Claude Code goes on
without a server that won't start, so try `pod-server <folder>` once first.

```sh
council check examples/with-you/moot.yaml   # asks each backend whether it can run
council run examples/with-you/moot.yaml
council render examples/with-you/with-you.jsonl -o with-you.md
```

`check` loads every participant's agent and runs its backend's own check, with the tools the moot
grants it, so a pod that isn't there, a Claude Code that can't be found or a granted MCP server that
clashes with one of the agent's own shows before anything is spent; `run` does the same before its
first turn, and names every participant that can't run. A granted tool the participant's backend
can't offer is left out, not refused: a pod brings its own, and Claude Code takes MCP servers only.
A granted server's `command` and `args` beginning `./` or `../` are relative to the moot file.
Participants on pydantic-ai need `pip install 'council-of-the-wise[pydantic-ai]'`; the other backends
come with the package.

A participant the moot renames (`name:`) takes that name in the conversation, so its backend knows
which messages were its own.

## The Moot

One YAML file per conversation:

```yaml
name: hello
opening: Say hello, in your own way, and keep it to a sentence.
host: host                        # who the opening is from
participants:
  - agent: agents/greeter.yaml    # an agent-commons spec, relative to this file
  - agent: agents/poet.yaml
    name: bard                    # how the transcript names them; the agent's own name otherwise
    tools:                        # capabilities granted for this conversation
      - MCP: {command: pod-server, args: [../pods/shop-data], id: shop-data}
order: round-robin                # each in turn; or open: everyone replies at once
pace: 2                           # seconds between turns; in an open moot, a seat's rest after it posts
president: bard                   # a seat that keeps the conversation orderly
scribe: greeter                   # a seat that keeps the record in the shared folder
stop:
  turns: 9                        # at most
  phrase: Goodbye                 # also once a turn contains this (the president's, if there is one)
  minutes: 90                     # also once a run has gone on this long
on_error: continue                # skip a failed turn; stop, the default, ends the moot there
failures_in_a_row: 3              # under continue, a participant failing this many running is out
cut_actions_at: 4000              # characters kept of each text in an action's input and result
shared: shared                    # the seats' shared folder; ./shared when left out, false for none
draft: plan.md                    # a file in the shared folder holding the current answer
blind_first_round: true           # each agent answers the opening before it sees another's turn
```

An unknown key is refused. `council check moot.yaml` loads every participant and says whether
the moot can run.

## The Run

Each turn, the next participant gets the whole conversation so far as messages (the host's opening
first, then every turn by speaker name) and its tools, and answers. The answer is written to the
transcript and added to the conversation; then the scheduler waits the pace. The tool calls it made
are the turn's actions, written with it, each piece of text in their input and result cut to
`cut_actions_at` characters, since a tool can return a whole file. A participant that
raises is written as a failed turn, and the moot stops or goes on as `on_error` says. Going on, a
participant whose turns fail `failures_in_a_row` times running loses its seat: the turn that cost it
says so in the transcript, and the others go on in the same order. The run ends at the turn limit,
at the phrase, at its minutes, at a failure under `stop`, when no one is left, or on request: `StopRequested`, raised
by a participant's backend, `watch` or `sleep`, stops it there. A turn it's raised in isn't written,
and is the same speaker's when the moot goes on.

```python
from pathlib import Path
from council_of_the_wise import Transcript, read_moot, run

outcome = run(read_moot("examples/hello/moot.yaml"), Transcript(Path("hello.jsonl")))
outcome.turns, outcome.stopped_by  # 7, "phrase"
```

`run` takes `load`, which loads each participant's agent (the command's tells a person's seat not
to show the turns it prints), `sleep` and `now` for tests, `opened` for a callback once every seat's
check has passed, `resumed` for one with the turns the transcript already held, `watch` for a
callback on each turn, `turns` and `pace` to override the spec, and `tracer` for the spans.

The command prints the opening as turn 0 once the moot is sure to run, then each turn as it's
taken, its later lines indented and the terminal's control codes taken out, so no line break in a
turn starts a line that looks like another turn's. A turn with nothing said is printed as a pass,
or, when it took actions, as saying nothing after them. Ctrl-C stops the moot with a line naming
the transcript.

## The President and the Scribe

Two seats can be given a job, in either order. The president keeps the conversation orderly: on its
question, moving, and out of circles. With a president, only its turn ends the moot at the phrase,
which keeps a seat that quotes the phrase from closing the conversation. The scribe keeps the record
in the shared folder: what's decided, what's open, the lists and diagrams; the others can still
write there. Each is told its job after its own instructions, at the start of each of its turns.
Both are optional, a role must name one of the seats, and a scribe needs a shared folder.

## The Open Order

`order: open` drops the turns. Every seat replies to the opening at once, and each reply goes into
the transcript as soon as it's done, numbered in the order they go in. A seat that has posted, or
kept quiet, waits until someone else posts, then reads the whole conversation and replies again.
A seat keeps quiet by replying `PASS` (in quotes or backticks, or with a bracketed line after it,
as a pod adds with its cost, is fine). Quiet isn't written unless the shared folder has changed
since the turn before: then it's a turn with no text and the changes. A waiting seat makes no call. Each seat is told the conversation is
open, after its own instructions and its role.

Replies cross. When a seat's reply is ready and someone else has posted since it last read, it gets
a second look: what came in, and its reply, to post as it is, rewrite, or drop as said already.
That's repeated while more comes in, up to a small limit, and then the reply goes in as it stands.
Each turn keeps how far its writer had read, as `read`. A call in progress is never cut short.

The pace is a seat's rest after it posts. A failed call is written as a failed turn, and the seat
tries again after its rest, or ten seconds when that's longer, which gives a pod that's starting
time to start; `on_error` and `failures_in_a_row` work as they do in turn. The run
ends at the turn limit, the phrase, its minutes, a failure under `stop`, every seat lost, Stop, or
quiet: with no person in the moot, a conversation in which every seat keeps quiet has nothing more
coming. Once it's ending no call starts, and the replies in progress are waited for and dropped,
as is a reply done after Stop or the time limit. A rest is cut short.

With seats writing at once, who changed a file in the shared folder can't be told. In an open moot
a turn's `shared` says what changed there since the turn before, and the briefing gives only the
turn a file was last changed by. Changes no turn showed, a dropped reply's, are an event on the
moot's span.

Seats think at once, which uses a usage limit about as many times faster as there are seats. A
person takes a seat in an open moot only at the bench: `run` refuses one.

## Going On From the Transcript

A moot whose transcript already holds turns goes on from it: stop one with Ctrl-C, run it again
later, and it picks up after the last turn written. The transcript goes beside the moot file, named
for the moot (`examples/hello/hello.jsonl`), or where `--transcript` says; starting over means
moving or removing it. Two moot files in one folder with one `name` are one conversation, sharing a
transcript: give each moot its own name. `check` takes `--transcript` as `run` does, and says
whether a run would go on, from how many turns, or that the moot has ended.

The conversation is the opening and every turn in the transcript, and the turns are numbered on
from its last. The moot is the moot file as it is now: a participant added since takes their place
in the order, one removed stays in the conversation as it was, and the next turn goes to whoever
follows the last speaker still in the moot; a moot stopped at a failed turn gives that turn back to
whoever failed it. Every seat is open again, including one lost to failures. The turn limit,
`--turns` included, counts the whole conversation, so a moot that reached it says nothing was left
to take until the limit is raised; one that ended at its phrase stays ended. A transcript of another
moot or of more than one conversation, one that can't be read back, and one that can't be written
are refused before any turn. A last line cut short, by a run killed as it wrote, is refused with how
to go on: remove that line.

The command prints the opening and the last round, one turn per participant, then a line saying
where it resumed and where the earlier turns are, and goes on. Each run is a trace of its own: a
resumed moot's span says the turn it resumed after and links to the last turn's span.

## A Person in the Moot

A participant whose agent runs on agent-commons' `human` backend is a person at the terminal. When
their turn comes they're shown their brief (the agent's instructions) the first time, asked for
their turn by name, and type it, ending it with a blank line. A blank line on its own passes. Ctrl-D
leaves: that turn fails, and so does each later one of theirs, so under `on_error: continue` they
lose their seat after `failures_in_a_row` and the agents go on. Ctrl-C ends the moot.

With `options.wait` on the person's agent, a number of seconds above zero and up to agent-commons'
`MAX_WAIT`, they have that long to send a first line, or the turn passes and the moot goes on. Once a
first line is in they have as long as they need; a short one stops the clock. A turn that runs out
is a pass, never a failure: the person keeps their seat and is asked again at their next turn, and
a moot whose person has walked away spends the wait on each of their turns. The wait needs a
terminal `select` can watch, which Windows' console isn't: there `check` and `run` refuse a seat
with one. The example's guest has one.

```sh
council run examples/with-you/moot.yaml
```

```
[0] host: What's the smallest useful thing to build next for a platform where agents and people...
[1] builder: I'd build a single shared channel: one append-only log...
[2] skeptic: Calling this "enough for an afternoon" is a claim without evidence...
guest, your brief: You're sitting in with a builder and a skeptic. Push either of them, ...
guest, your turn. A blank line ends it, and one on its own passes. Send your first line within ...
Both of you: what would it cost to build, in a day?

[3] guest: Both of you: what would it cost to build, in a day?
```

The command prints every turn, so when its standard output is the terminal it tells a person's
seat not to show them the conversation again, whatever their `show` says. With `--quiet`, or with
standard output sent to a file or a pipe, the seat shows them what was said since they last spoke
instead. The person reads standard error and types on standard input, and both have to be a
terminal: `check` and `run` refuse a moot with a person in it when they aren't. Their name in the
conversation is the agent's `name`, or the moot's `name:` for the participant.

## The Shared Folder

A conversation can only say things. A plan, a list or a diagram that several seats work on is better
kept as a file and changed in place than rewritten turn after turn. `shared` names one folder for
that, relative to the moot file; left out, it's `shared` beside it, and `false` turns it off.

Each agent is told at the start of its turn, after its own instructions, where the folder is, which
files are in it and who last changed each, and to say which files it wrote. A person isn't told:
the bench shows them. A pod seat that starts its own server is given the folder to write in, added
to the seat's `POD_WRITE_FOLDERS`, which context-pods reads, beside any folders the agent file names.
The folder is made before the first turn when a pod seat is given it; otherwise it's used once it's
there. A pod reached over HTTP has its own environment, out of reach from here, and a Claude Code
seat is told of the folder but can write in it only if its own tools let it.

Each turn's record lists what changed in the folder while it was taken: each file added, changed or
removed. That's seen by looking at the folder before the turn and after it, not by asking the
agent: a file a person changes meanwhile is put down to the turn too. Hidden files and links are
left out.

## The Draft

A conversation working something out needs one thing to agree on, and the last message isn't it.
`draft` names a file in the shared folder that holds the moot's current answer; it needs a shared
folder, and a path that leads out of it is refused. Left out, a moot has no draft.

Each agent is shown the draft at the start of its turn, after the shared folder's briefing: its
path, and its text, up to a length, or that it hasn't been written yet. It's asked to end its
message with two lines:

```
Draft: agree
Answer: sell the install
```

The first is where it stands on the draft as it was shown; the second, its own answer in a line.
A seat that wasn't shown the text, because it isn't written yet or can't be read, is asked for the
answer only, and a seat keeping quiet in an open moot leaves both out. A draft that isn't UTF-8
text isn't shown.
Both are read back into the turn's record, `agreement` and `answer`, so who stands where can be
seen without reading every turn. The lines stay in the text, since the transcript is what was said.
A turn that gives neither has neither. A person isn't asked, but what they type is read the same
way. The scribe is told the draft is theirs to keep; any seat that can write in the folder can
change it, and the turn's record shows it changed like any other file.

## The Judge

A long moot drifts: off its question, into circles, onto a side track. The president is a seat with
views of its own and notices late. `judge` names an agent that takes no turn in the order and reads
the moot after every `every` turns of the seats:

```yaml
judge:
  agent: agents/judge.yaml   # any agent-commons spec, relative to the moot file
  every: 4                   # required: each read is a model call, whether it speaks or not
  name: judge                # how the transcript names it; "judge" when left out
```

At each read the judge is told its job and the opening question, and the draft's name when there's
one. On course, it replies `PASS`, and nothing is written. Drifted, it writes one line steering the
moot back, which is a turn: it goes in the transcript marked `judge`, every seat reads it next, and
it counts toward `stop.turns`. It reads only when a seat's turn is left to hear it. A read that
fails is written as a failed turn and the moot goes on, whatever `on_error` says; the judge holds no
seat to lose, and its line can't end the moot at the phrase. What it changes in the shared folder
is its turn's, as a seat's is; a pass that changed something is written as a turn with no text. The
reads are counted from the transcript, so a moot that goes on reads where it would have run whole.
A person can't judge: nothing asks them out of the order.

A judge is for round-robin. An open moot has no turns to read after, and one with a judge is
refused, from the file and from the bench's order switch alike. `check` loads the judge's agent and
runs its backend's check with the seats', and the bench lists it beside them and counts no round
for it.

`scripts/judge_compare.py` measures whether a judge helps. It runs a moot that names a judge a few
times with it and a few times without, the arms taking turns. A judge's line takes a turn, so each
unjudged run is held to the seat turns of the judged run before it: both end on the same seat. Each
run starts from its own copy of the moot's shared folder. A grader of its own reads each run's
question and the last thing each seat said, without the judge's lines and without being told which
arm it's reading, and scores from 0 to 10 how nearly the end answers the question. A run that
stopped short of its limit or had a turn fail is reported and left out of the means, and
`report.md` gives each run and each arm's mean:

```bash
uv run python scripts/judge_compare.py examples/judged/moot.yaml --runs 3 --out ~/judged-runs
```

Every seat, the judge and the grader make real calls when their backends do. UNKNOWNS.md has what
the runs found.

## The Blind First Round

In round-robin the first seat sets the frame, and the rest anchor on it. With
`blind_first_round: true`, each agent answers the opening before it sees anyone else's turn: its turns are taken on the
opening alone until it has answered, by any turn that didn't fail, and from then on it sees the
whole transcript. In the open order that's each seat's first reply, posted as it stands, with no
second look at what came in meanwhile; a seat that keeps quiet on the opening has answered it too.

The turns are written as they're taken, each record marked `blind`, and the render marks them too. A
moot gone on from mid-round keeps the rest of it blind; one whose first round was taken in sight
isn't blinded after. A person's seat isn't blind, since they see what the bench or terminal has
shown them, and their turn neither starts nor ends the blind round. A blind turn is told there's a
draft, asked for its answer and told to leave the draft as it is, without its text. The shared
folder isn't blinded: a seat is told what's in it, and a pod can read what an earlier seat wrote
there. The judge reads everything, and a blind seat doesn't see its line. Decision 0020 has the
reasons.

## The Bench

`council ui` serves the bench, a page on this machine for trying moots by hand. It loads a moot
file (checked as `check` checks it, with the turns its transcript already holds) or a transcript to
read, takes the turns and pace to override, and starts and stops the moot, showing each turn as it's
taken: who's speaking, what they said, the model and tokens, and each action with its input and
result. Start goes on from the transcript, as `run` does. Beside the title, the count says where the
moot is: the turns taken of the most it takes, earlier turns included, and in round-robin the
round of the turn being taken. A seat that speaks again starts the next round, unless it's taking
back the turn it failed when the moot stopped.

Stop waits for the turn in progress, or in an open moot for the replies being written, which are
dropped. A pod's can take minutes. Until the moot stops, the button reads Stopping… and the line
under the turns names the seats it's waiting for, with the time since Stop; a page opened during
the wait counts from Stop too.

```sh
council ui examples/with-you/moot.yaml    # opens the page; --no-browser prints its address
```

A person's seat is taken at the page in place of the terminal. The person can send at any time:
Enter sends and Shift+Enter starts a new line. What they send between their turns is queued, shown
above the box, and posted as one message when their turn comes, with no wait. With nothing queued
they're asked: their `options.wait` is how long they have to send, shown as a countdown, the button
passes while the box is empty, and a turn not sent in time passes with what they typed still in the
box. At the terminal the wait counts to the first line; at the page it counts to Send. The queue
belongs to the moot and waits out a Stop, for as long as the bench is running. Leave does what
Ctrl-D does: that turn fails, and so does every later one of theirs in the run.

The Wait Out Usage Limits box, off until it's ticked, keeps a moot going through Claude's usage
limit. An agent's turn that fails on the limit isn't written: the bench waits until the reset time
the limit gives, and a minute more, or an hour when it gives none or the time has passed, and takes
the same turn again. The page says whose turn is waiting and until when. The turn is dated when it
began, as a person's is, and each wait is an event on its span. Stop ends the wait, and the turn is theirs
again when the moot goes on; unticking the box ends it too, and the turn fails as it would have.
The bench holds the box, so every page open on it shows the same, and it's off again when the bench
starts. `run` at the terminal doesn't wait.

Shared Files lists the folder of the moot shown, and each turn names the files it changed. A file
opens in a viewer: Markdown is rendered, with any Mermaid diagrams in it drawn, a `.mmd` file is
drawn as a diagram, and anything else shows as text. The bench sends a file only from inside the
folder, only as text, and only up to a megabyte. The scripts that draw (marked, DOMPurify and
Mermaid) are fetched from jsDelivr the first time a file needs them, each a pinned version checked
against its hash; offline, a file shows as text. What the Markdown makes is cleaned before it's
shown, diagrams are drawn in Mermaid's strict mode, and an image named from elsewhere isn't
fetched, since agents wrote them. A diagram that can't be drawn shows its source, and the others
in the file are still drawn.

An open moot shows which seats are writing, or looking again at a reply others crossed. A person's
message goes in as soon as it's sent, with no turn to wait for and no countdown; what they send
before the moot starts goes in when it does. Stop takes effect once the replies in progress are
done, and drops them; a message sent as it stops is kept for the next run, in the order it was
sent. Leave stops the moot waiting on the person, and it can end quiet.

Order, beside Turns and Pace, overrides the moot file's order for a run, and changing it during a
run switches the moot to the other order. Round-robin ends as Stop ends it, once the turn in
progress is written. Open ends once the replies being written are posted, as they stand, with no
second look and no new reply started; a message sent meanwhile waits for the person's turn, and a
seat waiting out a usage limit fails that turn, as unticking the box does. The run then goes on from
the transcript in the new order, numbered on and counted against the same turn limit. A seat that
lost its place, or a person who left, stays out after the switch, and a role it held goes with it.
The moot file isn't changed, and each run's span records its order. `stop.minutes` counts
from the switch, as it counts from a Start.

Each seat has an avatar, a small pixel portrait the bench draws from its name. A hash of the name
picks the hair, eyes, skin and clothes, and whether it wears a hard hat, so a seat looks the same on
every run and every machine, and nothing is fetched or paid for. The seats are listed down the left,
each avatar beside its name, and stay in view as the conversation scrolls; a narrow window puts them
in a row on top. A small avatar also sits beside each turn. A seat's avatar pulses while its agent
takes its turn, and twice as fast while its person types in the box. An agent's reply comes back
whole, so the page can't tell its thinking from its typing, and an agent pulses slowly for the
whole of its turn.

The server listens on 127.0.0.1 only, and every call needs the token in the address the command
prints, and a Host of 127.0.0.1 or localhost: a page from anywhere else could otherwise start a
moot and spend its participants' usage. It runs one moot at a time. Stop takes effect once the turn
in progress is written, or at once while a person is being asked, whose turn is theirs again when
the moot goes on. Ctrl-C at the command stops the moot the same way before it quits; a second one
quits at once. The page is light or dark as the system is, until its button picks one. It's one file
in the package, served by the standard library; apart from the scripts that draw shared files, the
bench needs nothing the package doesn't already have.

## The Trace

The moot is an OpenTelemetry span, and each turn a span inside it. A participant speaks inside its
turn's span, so a backend that passes a trace on puts what it calls in the moot's trace: a context
pod's telemetry names the turn as its parent, and so does Claude Code's when its own tracing is on.
A moot held inside a span of the caller's joins that span's trace. The command, when the program has
no span of its own, starts inside the trace `TRACEPARENT` and `TRACESTATE` name, as a Bash command
Claude Code runs while its tracing is on has them; they're read as W3C has them, whatever
`OTEL_PROPAGATORS` says. It says so when that trace isn't sampled, since the moot then sends no
spans; unset `TRACEPARENT` for a trace of the moot's own.

The ids are there with or without OpenTelemetry set up. Until a program sets up a provider, the
moot makes up its own ids and the transcript keeps them; once one is set up, they're the real
spans'. Installing the SDK isn't setting one up: a program that holds moots itself and wants real
spans sets up its own provider, as the command below does for itself. Made-up ids in a caller's
trace are sampled as the caller's span is; with no caller, as the sampler `OTEL_TRACES_SAMPLER`
names would sample a new trace (by default, every one). Claude Code records its spans only under a
sampled parent.

To send the spans to a collector, install the `otel` extra and say where in the usual variables:

```sh
pip install 'council-of-the-wise[otel]'
OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:4318 council run moot.yaml
```

The command sends over OTLP/HTTP, as service `council-of-the-wise` unless `OTEL_SERVICE_NAME` says
otherwise, and the exporter reads the other `OTEL_EXPORTER_OTLP_*` settings itself. It sends nothing
when `OTEL_TRACES_EXPORTER` leaves out `otlp`, and says so when the protocol asked for isn't
`http/protobuf`. It sets the program's provider, so anything else that speaks OpenTelemetry in the
run (the MCP library a pod is reached through, a pydantic-ai participant) is sent too. Under
`opentelemetry-instrument`, or in a program that has set up its own provider, the command leaves
that provider to do the sending.

## The Transcript

One JSON object a line, one line a turn: the moot, the turn number, the time, the speaker, the text,
the actions taken (tool, input, output), what changed in the shared folder, where the turn stands on
the draft and its answer (with a draft, when it gave them), the model, the tokens, and the moot's
trace id with the turn's span id. The trace fields use OpenTelemetry's names (`trace.id`, `span.id`,
`gen_ai.usage.input_tokens`), the same ones context pods write to their telemetry, so a reader can
join the two by trace id. Unlike telemetry, the transcript holds the text; that's its purpose.

`council render t.jsonl` writes it as Markdown: a heading per turn with its time and model,
the turn's text quoted (so no line of a reply can pass for a heading), the actions under each, and a
tally at the end.

## Development

Needs [uv](https://docs.astral.sh/uv/).

```sh
uv sync
uv run pre-commit install

uv run pytest                      # tests, with network access blocked
uv run mypy                        # types, strict
uv run ruff check                  # lint
uv run ruff format                 # formatting
uv run pre-commit run --all-files  # lint, formatting, types, file checks, staged secrets
uv run pre-commit run gitleaks-history --hook-stage manual  # secrets in every commit
```

The secret scan is gitleaks, which pre-commit builds the first time it runs, with a Go toolchain it
downloads for the purpose.

CI runs the hooks, scans every commit in the history for secrets, builds the wheel and runs the
tests on every pull request, across the supported Python versions. Dependabot proposes dependency
updates weekly, and security fixes as soon as they're published.
Main takes changes only through pull requests, and a pull request merges only once the checks
pass; `docs/decisions/0017` says how.

agent-commons comes from PyPI, where its name is `agents-commons`; `pyproject.toml` holds it to one
minor version.

`CONTRIBUTING.md` says how a change gets in, and which rules the checks hold it to.

## Releasing

1. In a pull request, run `uv version X.Y.Z`, which sets the version in both `pyproject.toml` and
   `uv.lock`, and give the version a section in `CHANGELOG.md`
2. Once it's merged, tag main and push the tag:

   ```sh
   git switch main && git pull
   git tag vX.Y.Z && git push origin vX.Y.Z
   ```

The tag starts the release workflow. It runs CI on the tagged commit, and refuses a tag on a commit
that isn't on main, a tag that doesn't match the version, and a version with no changelog notes.
Then it builds the package, checks its metadata, publishes it to PyPI through trusted publishing,
and creates the GitHub release with the changelog section as its notes. `docs/decisions/0003` says
why it works this way. PyPI has to know the publisher before the first release: project
`council-of-the-wise`, this repo, workflow `release.yml`, environment `pypi`.

## License

MIT.
