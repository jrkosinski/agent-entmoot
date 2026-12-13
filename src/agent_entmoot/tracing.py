"""The moot's trace: a span for the moot and one for each turn, through the OpenTelemetry API.

A turn's agent speaks inside its turn's span, so a backend that passes a trace on (agent-commons'
pod backend does) puts what it calls in the same trace, and the transcript keeps each turn's trace
and span ids to join them by. Until a program sets up an OpenTelemetry provider the API makes no
spans of its own, so the moot makes up its ids, in the caller's trace when there is one; once one is
set up, the ids are the real spans'. Installing the SDK isn't setting one up. Ids made up with no
caller are marked sampled: the moot records nothing itself, and Claude Code records its own spans
only under a sampled parent.

The command starts inside the trace TRACEPARENT and TRACESTATE name, when they're set, as they are
in a Bash command Claude Code runs while its tracing is on.

The command sets one up and sends the spans to a collector when the `otel` extra is installed and
OTEL_EXPORTER_OTLP_ENDPOINT, or OTEL_EXPORTER_OTLP_TRACES_ENDPOINT, says where, unless
OTEL_TRACES_EXPORTER leaves OTLP out. It sends over OTLP/HTTP, and the exporter reads the other
OTEL_EXPORTER_OTLP_* settings itself. A program that holds moots of its own sets up its own
provider.
"""

from __future__ import annotations

import contextlib
import os
import secrets
import sys
from collections.abc import Iterator
from typing import TYPE_CHECKING

from opentelemetry import context as otel_context
from opentelemetry import trace
from opentelemetry.trace import NonRecordingSpan, ProxyTracerProvider, SpanContext, TraceFlags
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator
from opentelemetry.util.types import Attributes, AttributeValue

if TYPE_CHECKING:
    from opentelemetry.sdk.trace import TracerProvider as SdkTracerProvider

NAME = "agent_entmoot"
SERVICE = "agent-entmoot"
ENDPOINTS = ("OTEL_EXPORTER_OTLP_ENDPOINT", "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT")
PROTOCOLS = ("OTEL_EXPORTER_OTLP_TRACES_PROTOCOL", "OTEL_EXPORTER_OTLP_PROTOCOL")  # first wins
NEEDS_EXTRA = (
    "{endpoint} is set, but sending spans needs the otel extra: pip install 'agent-entmoot[otel]'"
)
WRONG_PROTOCOL = "{name} is {protocol}, but the command sends spans over http/protobuf only"

_set_here: SdkTracerProvider | None = None  # the provider _provider set up for the program

TurnAttributes = dict[str, AttributeValue]


def tracer() -> trace.Tracer:
    """The moot's tracer, from whatever provider the program set up, if any."""
    return trace.get_tracer(NAME)


def start(using: trace.Tracer, name: str, attributes: Attributes = None) -> trace.Span:
    """A span in the current one's trace, with ids of its own even when no provider makes spans."""
    parent = trace.get_current_span().get_span_context()
    span = using.start_span(name, attributes=attributes)
    made = span.get_span_context()
    if made.is_valid and made.span_id != parent.span_id:
        return span
    # The API's own tracer gives back the caller's span, or none: neither is this one's.
    span_id = secrets.randbits(64) or 1
    if not parent.is_valid:
        return NonRecordingSpan(
            SpanContext(
                secrets.randbits(128) or 1,
                span_id,
                is_remote=False,
                trace_flags=TraceFlags(TraceFlags.SAMPLED),
            )
        )
    # In the caller's trace, sampled or not as the caller's span is, and carrying its state.
    return NonRecordingSpan(
        SpanContext(
            parent.trace_id,
            span_id,
            is_remote=False,
            trace_flags=parent.trace_flags,
            trace_state=parent.trace_state,
        )
    )


def started_in() -> otel_context.Context:
    """The trace the program was started in, from TRACEPARENT and TRACESTATE; none when unset."""
    carrier = {k.lower(): os.environ[k] for k in ("TRACEPARENT", "TRACESTATE") if k in os.environ}
    return TraceContextTextMapPropagator().extract(carrier)


def ids(span: trace.Span) -> tuple[str, str]:
    """A span's trace id and span id, as hex."""
    context = span.get_span_context()
    return trace.format_trace_id(context.trace_id), trace.format_span_id(context.span_id)


def _setting(name: str) -> str:
    return os.environ.get(name, "").strip()


def _sends() -> bool:
    """Whether the settings ask for spans sent over OTLP/HTTP; a word on stderr if they can't be."""
    endpoint = next((name for name in ENDPOINTS if _setting(name)), None)
    if endpoint is None or _setting("OTEL_SDK_DISABLED").lower() == "true":
        return False
    exporters = _setting("OTEL_TRACES_EXPORTER")
    if exporters and "otlp" not in {e.strip() for e in exporters.split(",")}:
        return False
    name = next((name for name in PROTOCOLS if _setting(name)), None)
    if name is not None and _setting(name) != "http/protobuf":
        sys.stderr.write(WRONG_PROTOCOL.format(name=name, protocol=_setting(name)) + "\n")
        return False
    return True


def _provider() -> SdkTracerProvider | None:
    """The provider the command sends through, set up for the program the first time it's asked."""
    global _set_here
    current = trace.get_tracer_provider()
    if _set_here is not None and current is _set_here:
        return _set_here
    if not _sends() or not isinstance(current, ProxyTracerProvider):
        return None
    try:
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        from opentelemetry.sdk.resources import SERVICE_NAME, Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor
    except ImportError:
        endpoint = next(name for name in ENDPOINTS if _setting(name))
        sys.stderr.write(NEEDS_EXTRA.format(endpoint=endpoint) + "\n")
        return None
    resource = Resource.create()
    if str(resource.attributes.get(SERVICE_NAME, "")).startswith("unknown_service"):
        resource = resource.merge(Resource({SERVICE_NAME: SERVICE}))
    provider = TracerProvider(resource=resource)  # shut down, and its spans sent, at exit
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
    # Set for the whole program, so a backend's own spans (pydantic-ai's, say) are sent too.
    trace.set_tracer_provider(provider)
    _set_here = provider
    return provider


@contextlib.contextmanager
def exporting() -> Iterator[trace.Tracer | None]:
    """Send the spans made inside to the collector the environment names; the tracer to make them.

    Nothing when the environment names none, when its settings say not to send over OTLP/HTTP, or
    when the program has set up a provider of its own (`opentelemetry-instrument`, say), which is
    left to do its own sending. The provider set up here stays for the rest of the program.
    """
    provider = _provider()
    if provider is None:
        yield None
        return
    try:
        yield provider.get_tracer(NAME)
    finally:
        provider.force_flush()  # what the moot made is sent before the command goes on
