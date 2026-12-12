"""The moot's trace: a span for the moot and one for each turn, through the OpenTelemetry API.

A turn's agent speaks inside its turn's span, so a backend that passes a trace on (agent-commons'
pod backend does) puts what it calls in the same trace, and the transcript keeps each turn's trace
and span ids to join them by. With no OpenTelemetry SDK installed the API makes no spans of its own,
so the moot makes up its ids, in the caller's trace when there is one; with an SDK the ids are the
real spans'.

The command sends the spans to a collector when the `otel` extra is installed and
OTEL_EXPORTER_OTLP_ENDPOINT, or OTEL_EXPORTER_OTLP_TRACES_ENDPOINT, says where. The SDK reads the
other OTEL_* settings itself. A program that holds moots of its own sets up its own SDK.
"""

from __future__ import annotations

import contextlib
import secrets
import sys
from collections.abc import Iterator, Mapping

from opentelemetry import trace
from opentelemetry.trace import NonRecordingSpan, ProxyTracerProvider, SpanContext
from opentelemetry.util.types import Attributes, AttributeValue

NAME = "agent_entmoot"
SERVICE = "agent-entmoot"
ENDPOINTS = ("OTEL_EXPORTER_OTLP_ENDPOINT", "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT")
NEEDS_EXTRA = (
    "{endpoint} is set, but sending spans needs the otel extra: pip install 'agent-entmoot[otel]'"
)


TurnAttributes = dict[str, AttributeValue]


def tracer() -> trace.Tracer:
    """The moot's tracer, from whatever provider the program set up, if any."""
    return trace.get_tracer(NAME)


def start(using: trace.Tracer, name: str, attributes: Attributes = None) -> trace.Span:
    """A span in the current one's trace, with ids of its own even when no SDK makes real spans."""
    parent = trace.get_current_span().get_span_context()
    span = using.start_span(name, attributes=attributes)
    made = span.get_span_context()
    if made.is_valid and made.span_id != parent.span_id:
        return span
    # The API's own tracer gives back the caller's span, or none: neither is this one's.
    trace_id = parent.trace_id if parent.is_valid else secrets.randbits(128) or 1
    return NonRecordingSpan(SpanContext(trace_id, secrets.randbits(64) or 1, is_remote=False))


def ids(span: trace.Span) -> tuple[str, str]:
    """A span's trace id and span id, as hex."""
    context = span.get_span_context()
    return trace.format_trace_id(context.trace_id), trace.format_span_id(context.span_id)


@contextlib.contextmanager
def exporting(environ: Mapping[str, str]) -> Iterator[trace.Tracer | None]:
    """Send the spans made inside to the collector the environment names; the tracer to make them.

    Nothing when the environment names none, when OTEL_SDK_DISABLED is set, or when the program
    has set up a provider already (`opentelemetry-instrument`, say), which is left to do its own.
    """
    endpoint = next((name for name in ENDPOINTS if environ.get(name)), None)
    switched_off = environ.get("OTEL_SDK_DISABLED", "").strip().lower() == "true"
    if endpoint is None or switched_off:
        yield None
        return
    if not isinstance(trace.get_tracer_provider(), ProxyTracerProvider):
        yield None
        return
    try:
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        from opentelemetry.sdk.resources import SERVICE_NAME, Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor
    except ImportError:
        sys.stderr.write(NEEDS_EXTRA.format(endpoint=endpoint) + "\n")
        yield None
        return
    resource = Resource.create()
    if str(resource.attributes.get(SERVICE_NAME, "")).startswith("unknown_service"):
        resource = resource.merge(Resource({SERVICE_NAME: SERVICE}))
    provider = TracerProvider(resource=resource)
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
    # Set for the whole program, so a backend's own spans (pydantic-ai's, say) are sent too.
    trace.set_tracer_provider(provider)
    try:
        yield provider.get_tracer(NAME)
    finally:
        provider.shutdown()  # sends what's left before the command exits
