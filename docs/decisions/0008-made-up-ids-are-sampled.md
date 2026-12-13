# 0008: Made-Up Ids Are Sampled, and the Command Starts Inside TRACEPARENT

Decided 2026-12-14.

## Decision

Ids a moot makes up with no caller are sampled as the sampler `OTEL_TRACES_SAMPLER` names would
sample a new trace: every one by default, none under `always_off` or `parentbased_always_off`, and
by the trace id under a ratio, as OpenTelemetry's SDK reads it. Made up in a caller's trace, they
keep the caller's flag, as before. This replaces decision 0006's "made up with no caller, they
aren't sampled".

The command, when the program has no span of its own, takes `TRACEPARENT` and `TRACESTATE` from
its environment as the moot's parent, read as W3C has them, and says on stderr when that trace
isn't sampled. They're W3C's names, and Claude Code writes them as W3C does, so `OTEL_PROPAGATORS`
doesn't change how they're read; reading them through it stopped the command starting when it
named a propagator that isn't installed, and lost them when it left W3C's out. A participant whose
libraries read it, the MCP library a pod is reached through among them, still fails on such a
name, as anything built on OpenTelemetry's propagators does. `BAGGAGE` is left alone: no backend
passes it on as part of a trace (14 December, the review of agent-commons PR #9).

`OTEL_PROPAGATORS=none` doesn't keep the moot out of the environment's trace. Unsetting
`TRACEPARENT` does, and `none` would also switch off what Claude Code, a child reading the same
variables, passes on.

## Why

- agent-commons now gives a Claude Code participant its turn's span as `TRACEPARENT` (its decision
  0010), and Claude Code records its own spans only under a sampled parent. With unsampled made-up
  ids, a participant on Claude Code with its tracing on recorded nothing in any moot without a
  provider of its own, where before it recorded its spans as a trace of their own. The review of
  agent-commons PR #8 found it
- A made-up trace has no sampler of the moot's behind it, but the environment may name one, and
  Claude Code reads the same variables: a sampler set to record a tenth of its traces, or none,
  should still do that under a moot. The moot records nothing of the trace either way, and a pod
  keeps its telemetry whatever the flag says
- A caller's flag is the caller's decision, so a moot inside an unsampled span stays unsampled
- A program knows it was started for this run, as agent-commons decision 0010 has it. Claude Code
  sets `TRACEPARENT` on the Bash commands it runs while its tracing is on, and a moot run from one
  goes under the command's span. A span the program already has is closer, so it comes first
- An unsampled `TRACEPARENT` is the caller's decision, and the moot follows it, but a command that
  sends nothing to the collector it was pointed at says why. Unsetting the variable is the way out;
  a flag for it would be a second way to say the same thing

## Consequences

- The live check (14 December, one turn of a participant on Claude Code and Haiku, Claude Code's
  tracing on, sent over OTLP/HTTP JSON, which the command refuses for itself and so made up the
  moot's ids): Claude Code's `claude_code.interaction` span was in the moot's trace, its parent the
  turn's span the transcript names
- A collector shows Claude Code's spans under a parent it never received, when the moot sends none
