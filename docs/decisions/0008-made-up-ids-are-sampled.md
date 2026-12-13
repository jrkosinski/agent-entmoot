# 0008: Made-Up Ids Are Sampled, and the Command Starts Inside TRACEPARENT

Decided 2026-12-14.

## Decision

Ids a moot makes up with no caller are marked sampled. Made up in a caller's trace, they keep the
caller's flag, as before. This replaces decision 0006's "made up with no caller, they aren't
sampled".

The command takes `TRACEPARENT` and `TRACESTATE` from its environment as the moot's parent.

## Why

- agent-commons now gives a Claude Code participant its turn's span as `TRACEPARENT` (its decision
  0010), and Claude Code records its own spans only under a sampled parent. With unsampled made-up
  ids, a participant on Claude Code with its tracing on recorded nothing in any moot without a
  provider of its own, where before it recorded its spans as a trace of their own. The review of
  agent-commons PR #8 found it
- A made-up trace has no sampler behind it to respect. The moot records nothing of it either way,
  and what it calls records under it only when it's marked sampled. A pod keeps its telemetry
  whatever the flag says
- A caller's flag is the caller's decision, so a moot inside an unsampled span stays unsampled
- A program knows it was started for this run, as agent-commons decision 0010 has it. Claude Code
  sets `TRACEPARENT` on the Bash commands it runs while its tracing is on, and a moot run from one
  goes under the command's span

## Consequences

- The live check (14 December, one turn of a participant on Claude Code and Haiku, Claude Code's
  tracing on, sent over OTLP/HTTP JSON, which the command refuses for itself and so made up the
  moot's ids): Claude Code's `claude_code.interaction` span was in the moot's trace, its parent the
  turn's span the transcript names
- A collector shows Claude Code's spans under a parent it never received, when the moot sends none
