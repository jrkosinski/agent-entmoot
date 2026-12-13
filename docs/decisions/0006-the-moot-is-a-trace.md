# 0006: The Moot Is a Trace, and Its Turns Are Spans

Decided 2026-12-12, John's calls.

## Decision

A moot is an OpenTelemetry span, and each turn a span inside it, made through the OpenTelemetry API.
The transcript's trace and span ids are those spans'. A participant speaks inside its turn's span, so
a backend that passes a trace on (agent-commons' pod backend, decision 0008 there) puts what it
calls in the moot's trace.

The ids come first and sending them is extra. Until a program sets up a provider the API makes no
spans, and the moot makes up its own ids. Sending is the `otel` extra, the SDK and its OTLP/HTTP
exporter, switched on by OTEL_EXPORTER_OTLP_ENDPOINT. The command sets up a provider for the
program, once; a program holding moots itself sets up its own.

## Why

- John's call: the OpenTelemetry API over ids of the package's own. Anything else in the run that
  speaks it, the MCP library and pydantic-ai among them, joins the same trace without being asked
- John's call: ids now, export as an extra. A transcript that can be joined to a pod's telemetry by
  trace id is worth having before any collector is, and the SDK and exporter are weight that most
  runs don't need
- The command sets the program's provider, not only the moot's tracer, so the spans of what the
  participants call are sent with the moot's own

## Consequences

- The live check (13 December, a builder on Claude Code and the personal-context pod, two turns on
  Haiku, sent to a stand-in collector): the collector got the moot's span with both turns inside
  it, and the MCP library's spans for the pod's ask inside the pod's turn. The pod's own telemetry
  named that turn's span as its parent, and the transcript's ids matched the spans'
- Made-up ids are sampled when the caller's span is, and carry its trace state, so a moot doesn't
  cut a sampled trace short. Made up with no caller, they aren't sampled: they're for joining a
  transcript to a pod's telemetry, which keeps them whatever the flag says. Replaced 14 December by
  this repo's decision 0008 (`0008-made-up-ids-are-sampled.md`): made up with no caller, they're
  sampled as the environment's sampler would sample a new trace
