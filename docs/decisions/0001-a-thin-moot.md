# 0001: A Thin Moot Over Agent Commons

Decided 2026-12-12.

## Decision

The package is a conversation spec, a scheduler and a transcript. What an agent is, how it's
described and what runs it belong to agent-commons, which this package depends on. What a context
pod knows and how it answers belong to context-pods, reached through agent-commons' `pod` backend
when it exists. The moot adds who speaks when, how fast, when it stops, and the record.

Round-robin is the first and only turn order. The whole conversation goes to every participant on
every turn. A failed turn is a fact of the conversation: it's recorded, and the spec says whether
the moot goes on.

## Why

- The question that started the project was whether to refactor IdeaWise's agent_runtime into
  something reusable. A stripped runtime would still have been a one-agent server with no
  conversation in it. The reusable part became agent-commons; this package is the conversation,
  and it stays small by owning only that
- Round-robin needs no judgment and tests on scripted agents. A moderator order needs a model and
  comes once there's one to run
- A transcript that holds the text is the output the project exists for. Telemetry logs,
  deliberately, hold none

## Consequences

- A change to how agents are specified or run is a change to agent-commons, and this package picks
  it up through its pin
- A new turn order or stop rule is a key in the moot spec and a branch in the scheduler, with a
  scripted test
- The transcript's trace fields use OpenTelemetry's names so a reader can join it to a pod's
  telemetry by trace id
