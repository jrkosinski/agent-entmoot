# Changelog

Every release, newest first. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/). The release workflow publishes a version's section as
its GitHub release notes.

## [Unreleased]

### Added

- The blind first round: `blind_first_round: true` in the moot file has each agent answer the
  opening before it sees anyone else's turn, in round-robin and the open order. Its turns are marked
  `blind` in the record and the render, and `check` says the round is blind
- The judge compared: `scripts/judge_compare.py` runs a moot with its judge and without, a few
  times each, and a grader scores blind how nearly each run's end answers its question.
  `examples/judged` is the moot it was first run on
- The judge: `judge` in the moot file names an agent out of the order that reads the moot after
  every `every` turns of the seats, against its opening question. On course it keeps quiet;
  drifted, it writes one line steering the moot back, a turn marked `judge` in the record. For
  round-robin only. `check` and the bench load and check it with the seats
- The draft: `draft` in the moot file names a file in the shared folder that holds the current
  answer. Each agent is shown it at the start of its turn and asked to end with `Draft: agree` or
  `Draft: disagree` and an `Answer:` line, which the turn's record keeps as `agreement` and
  `answer`. The render and the bench show where each turn stands
- Main protected: changes only through pull requests whose CI checks pass, and release tags made
  only by an admin, as GitHub rulesets in `.github/rulesets/`; the `pypi` environment deploys only
  from a release tag

### Changed

- The bench shows what Stop waits for: the button reads Stopping… and the line under the turns
  names the seats still writing, with the time since Stop. The `stopping` event says how long ago
  Stop was asked, as `since`
- The README lists the examples by what they need, those that run without a context pod first,
  and the two that need one say so
- The agent-commons dependency is named `agents-commons`, its name on PyPI, which refused
  `agentcommons`, and comes from there as a version, where it was a commit of its repo. The import
  is still `agent_commons`
- Renamed from agent-entmoot: the package is `council-of-the-wise`, the module `council_of_the_wise`,
  and the command `council`. A conversation is still a moot, and its file is still `moot.yaml`. The
  bench's token header is `X-Council-Token` (decision 0016)

### Added

- The bench's tab icon: two speech bubbles in its greens
- The bench's count: beside the title, the turns a moot has taken of the most it takes, and in
  round-robin the round it's on
- The bench's Order: the order a run takes, over the moot file's, and switched during a run. An
  open moot switched to round-robin posts the replies being written before it goes on
- Avatars on the bench: each seat gets a pixel portrait drawn from its name, the same every time,
  shown beside its name in a column of the seats on the left, and beside each turn. A seat's avatar pulses while its agent takes its
  turn, and twice as fast while its person types
- The open order: `order: open` has every seat reply at once, each reply going in as soon as it's
  done. A seat replies again once someone else has posted, keeps quiet with `PASS`, and gets a
  second look at a reply others crossed, to post, rewrite or drop. Each turn keeps how far its
  writer had read. A person's message comes in from the bench as soon as it's sent, and the page
  shows which seats are writing
- The president and the scribe: `president` and `scribe` in the moot file name seats told of their
  jobs each turn, in either order. With a president, only its turn ends the moot at the phrase
- `stop.minutes`: a run stops once it has gone on this long, `stopped_by: time`
- The shared folder: `shared` in the moot file names a folder the seats keep files in, `./shared`
  by default. Each agent is told where it is and what's in it at the start of its turn, a pod seat
  is given it to write in through `POD_WRITE_FOLDERS`, and each turn's record lists the files it
  added, changed or removed. The bench lists the folder and opens its files, drawing Markdown and
  Mermaid diagrams
- `council ui`: the bench, a page on this machine that loads a moot or a transcript, runs and
  stops the moot, and shows each turn as it's taken. A person's seat is taken there: they can send
  at any time, what they send between their turns is posted as one message at the next, and
  `options.wait` is a countdown to Send when they're asked. The page is light or dark as the system
  is, or as its button is set
- The bench's Wait Out Usage Limits box: an agent's turn that fails on Claude's usage limit is
  taken again after the reset time the limit gives, or every hour when it gives none or the time
  has passed, and the failure isn't written
- `StopRequested`, raised by a participant's backend, `watch` or `sleep`, stops a moot between turns
  or in one, `stopped_by: request`, with its spans closed as no error
- A moot goes on from its transcript: run it again and it picks up after the last turn written,
  with the conversation so far, the turns numbered on and the turn limit counting them all. A
  participant added since takes their place, one removed stays in the conversation, every seat is
  open again, and a moot ended at its phrase stays ended. The command shows the opening and the last
  round, says where it resumed, and `check`, which takes `--transcript`, says whether a run would go
  on. `run` takes `resumed`, and a resumed moot's span links to the last turn's
- A person can take a seat, on agent-commons' `human` backend: shown their brief, asked for each
  turn at the terminal, a blank line to end it or, on its own, to pass. `examples/with-you` seats
  you beside two agents on Claude Code
- A person's seat can set a wait (agent-commons' `options.wait`): a first line not sent in time and
  the turn passes, the moot going on without them. The `with-you` example's guest has one
- The command prints the opening as turn 0, once the moot is sure to run, and a turn with nothing
  said as a pass, or as saying nothing after its actions. When its standard output is the terminal,
  it tells a person's seat not to show the turns it prints, so no one reads them twice
- The command prints a turn's later lines indented and its control characters taken out, so no line
  break in a turn starts a line that looks like another's, and no turn works the terminal
- Ctrl-C stops the moot with a line naming the transcript, exit code 130
- `run` takes `opened`, called once every seat's check has passed, before the first turn
- `examples/the-records`: an agent on Claude Code is granted a context pod as an MCP server by the
  moot and asks it before answering, each call one of the turn's actions
- `cut_actions_at`: the characters the transcript keeps of each piece of text in an action's input
  and result. A longer one is cut, with its length after it, and the action is marked `cut`; every
  key stays, and what JSON can't hold is kept as its repr. Left out, it takes the spec module's
  default
- `failures_in_a_row`: under `on_error: continue`, a participant whose turns fail that many times
  running loses its seat, and the transcript, the turn's span and the outcome say so. With no one
  left the moot stops, `stopped_by: failures`. Left out, it takes the spec module's default
- The command starts inside the trace `TRACEPARENT` and `TRACESTATE` name, read as W3C has them,
  when the program has no span of its own, and says so when that trace isn't sampled
- An example moot, `three-voices`: two agents on headless Claude Code and one context pod, ten turns
- The render names each turn's model

- A `pydantic-ai` extra, for participants on agent-commons' pydantic-ai backend
- The moot is an OpenTelemetry span and each turn a span inside it; the transcript's ids are the
  spans', and a participant speaks inside its turn's span, so a context pod joins the moot's trace
- An `otel` extra: with it, the `council run` command sends the spans to the collector
  `OTEL_EXPORTER_OTLP_ENDPOINT` names, over OTLP/HTTP, unless `OTEL_TRACES_EXPORTER` leaves OTLP out

### Changed

- The transcript's default place is beside the moot file, named for the moot; it had been the
  current directory, where a run from anywhere else missed it
- `run` goes on from a transcript that already holds turns of the moot, and its `turns`, like the
  command's `--turns`, counts the whole conversation, the transcript's turns included. A program
  that reused a transcript for a new conversation now goes on from the old one
- agentcommons is pinned at the commit where a Claude Code participant joins its turn's trace, and
  a stdio server whose command isn't a program is refused at `check`. Before it, the pin was where
  its pydantic-ai backend starts MCP servers over stdio and a server's `env` can name this process's
  variables, with the `pod` extra
- With that pin, a granted stdio server's `command` and `args` take `${VAR}` and `${VAR:-default}`
  as its `env` does, and one naming a variable that's unset with no default is refused; a server's
  `env` that sets `TRACEPARENT`, `TRACESTATE`, `POD_TRACE_ID` or `POD_PARENT_SPAN` is refused; and
  a trace in this process's environment no longer reaches Claude Code or a pod, which get their
  turn's
- Ids a moot makes up with no caller are sampled as the sampler `OTEL_TRACES_SAMPLER` names would
  sample a new trace, every one by default, so a participant on Claude Code with its tracing on
  records its spans under them. They weren't sampled before
- `check`, and `run` before its first turn, ask each participant's backend whether it can run with
  the tools the moot grants it, and name every participant that can't. With agentcommons at
  d7730c9 the checks are stricter: a pydantic-ai participant whose provider has no key set, a Claude
  Code that can't be confined and a scripted agent with no lines are refused there, before a turn
- The render quotes each turn's text

### Fixed

- A granted MCP server's `command` and `args` beginning `./` or `../` are relative to the moot
  file; before, each backend read them from somewhere else
- A participant renamed in the moot takes that name in the conversation; before, its backend
  didn't know its own messages, and a scripted one repeated itself
- `render` of a transcript that isn't there is an error, not an empty document

## [0.0.1] - 2026-12-12

The first version, as the repo started.

### Added

- The moot spec: participants (agent-commons specs with a name and tools each), the host and the
  opening, round-robin order, the pace, the stop rule (a turn limit and a phrase) and `on_error`
- The scheduler: every participant in turn with the whole conversation so far, the pace between
  turns, a failed turn recorded and the moot stopped or continued
- The transcript: one JSON line a turn with the text, actions, model, tokens and OpenTelemetry
  trace fields, and a Markdown render
- The `council-of-the-wise` command: `check`, `run` and `render`
- An example moot of three scripted agents that runs offline
- The tooling: uv, ruff, mypy strict, pytest with the network blocked, pre-commit with gitleaks,
  CI on every pull request, Dependabot, and a tag-driven release through trusted publishing

[Unreleased]: https://github.com/jrkosinski/council-of-the-wise/compare/v0.0.1...HEAD
[0.0.1]: https://github.com/jrkosinski/council-of-the-wise/releases/tag/v0.0.1
