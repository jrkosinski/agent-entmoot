"""The moot's trace: a span for the moot and one for each turn, through the OpenTelemetry API.

A turn's agent speaks inside its turn's span, so a backend that passes a trace on (agent-commons'
pod backend does) puts what it calls in the same trace, and the transcript keeps each turn's trace
and span ids to join them by. Until a program sets up an OpenTelemetry provider the API makes no
spans of its own, so the moot makes up its ids, in the caller's trace when there is one; once one is
set up, the ids are the real spans'. Installing the SDK isn't setting one up. Ids made up with no
caller are sampled as the sampler OTEL_TRACES_SAMPLER names would sample a new trace: the moot
records nothing itself, and Claude Code records its own spans only under a sampled parent.

The command starts inside the trace TRACEPARENT and TRACESTATE name, when the program has no span
of its own: a Bash command Claude Code runs while its tracing is on has them.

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
from collections.abc import Iterator, Sequence
from typing import TYPE_CHECKING

from opentelemetry import context as otel_context
from opentelemetry import trace
from opentelemetry.trace import NonRecordingSpan, ProxyTracerProvider, SpanContext, TraceFlags
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator
from opentelemetry.util.types import Attributes, AttributeValue

if TYPE_CHECKING:
    from opentelemetry.sdk.trace import TracerProvider as SdkTracerProvider

NAME = "council_of_the_wise"
SERVICE = "council-of-the-wise"
ENDPOINTS = ("OTEL_EXPORTER_OTLP_ENDPOINT", "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT")
PROTOCOLS = ("OTEL_EXPORTER_OTLP_TRACES_PROTOCOL", "OTEL_EXPORTER_OTLP_PROTOCOL")  # first wins
NEEDS_EXTRA = (
    "{endpoint} is set, but sending spans needs the otel extra: "
    "pip install 'council-of-the-wise[otel]'"
)
WRONG_PROTOCOL = "{name} is {protocol}, but the command sends spans over http/protobuf only"
CARRIED = ("TRACEPARENT", "TRACESTATE")  # a trace in the environment, as W3C names it
NOT_SAMPLED = (
    "TRACEPARENT names a trace that isn't sampled, and the moot follows it: it sends no spans, and "
    "Claude Code records none. Unset TRACEPARENT for a trace of the moot's own"
)
ID_RANGE = 1 << 64  # a ratio sampler reads the trace id's low 64 bits

_set_here: SdkTracerProvider | None = None  # the provider _provider set up for the program

TurnAttributes = dict[str, AttributeValue]


def tracer() -> trace.Tracer:
    """The moot's tracer, from whatever provider the program set up, if any."""
    return trace.get_tracer(NAME)


def start(
    using: trace.Tracer,
    name: str,
    attributes: Attributes = None,
    links: Sequence[trace.Link] = (),
) -> trace.Span:
    """A span in the current one's trace, with ids of its own even when no provider makes spans."""
    parent = trace.get_current_span().get_span_context()
    span = using.start_span(name, attributes=attributes, links=links)
    made = span.get_span_context()
    if made.is_valid and made.span_id != parent.span_id:
        return span
    # The API's own tracer gives back the caller's span, or none: neither is this one's.
    span_id = secrets.randbits(64) or 1
    if not parent.is_valid:
        trace_id = secrets.randbits(128) or 1
        flags = TraceFlags.SAMPLED if root_sampled(trace_id) else TraceFlags.DEFAULT
        return NonRecordingSpan(
            SpanContext(trace_id, span_id, is_remote=False, trace_flags=TraceFlags(flags))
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


def root_sampled(trace_id: int) -> bool:
    """Whether the sampler OTEL_TRACES_SAMPLER names would sample a new trace with this id.

    A parent-based sampler decides a new trace by its root half. One it doesn't know samples it, as
    OpenTelemetry's SDK falls back to its default, parent-based always-on.
    """
    root = _setting("OTEL_TRACES_SAMPLER").lower().removeprefix("parentbased_")
    if root == "always_off":
        return False
    if root != "traceidratio":
        return True
    try:
        ratio = min(max(float(_setting("OTEL_TRACES_SAMPLER_ARG") or "1"), 0.0), 1.0)
    except ValueError:
        ratio = 1.0
    return trace_id % ID_RANGE < round(ratio * ID_RANGE)


def started_in() -> otel_context.Context:
    """The context the command holds a moot in: the program's, or the trace its environment names.

    A span the program already has is kept. Without one, TRACEPARENT and TRACESTATE are read as W3C
    has them, whatever OTEL_PROPAGATORS says, since they're W3C's names and Claude Code writes them;
    with a word on stderr when the trace isn't sampled.
    """
    current = otel_context.get_current()
    carrier = {k.lower(): os.environ[k] for k in CARRIED if k in os.environ}
    if not carrier or trace.get_current_span(current).get_span_context().is_valid:
        return current
    found = TraceContextTextMapPropagator().extract(carrier, context=current)
    parent = trace.get_current_span(found).get_span_context()
    if parent.is_valid and not parent.trace_flags.sampled:
        sys.stderr.write(NOT_SAMPLED + "\n")
    return found


def link_to(trace_id: str, span_id: str) -> list[trace.Link]:
    """A link to the span with these hex ids, as a transcript keeps them; none if they're not."""
    try:
        context = SpanContext(int(trace_id, 16), int(span_id, 16), is_remote=True)
    except ValueError:
        return []
    return [trace.Link(context)] if context.is_valid else []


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
