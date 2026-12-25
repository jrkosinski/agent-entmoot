"""The moot's trace: a span for the moot, one for each turn, and the spans sent to a collector."""

from __future__ import annotations

import os
import subprocess
import sys
import threading
from collections.abc import Iterator, Sequence
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from agent_commons import Agent, AgentSpec, Capability, Message, Turn, Usage, agent_from, load
from opentelemetry import baggage, trace
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import (
    NonRecordingSpan,
    ProxyTracerProvider,
    SpanContext,
    StatusCode,
    TraceFlags,
    TraceState,
)

from conftest import failing_loader
from council_of_the_wise import StopRequested, Transcript, read_moot, run
from council_of_the_wise.cli import main
from council_of_the_wise.tracing import exporting, root_sampled, started_in

CALLER = SpanContext(trace_id=0x5CA1AB1E << 96, span_id=0x0DDBA11 << 32, is_remote=False)


class Watching:
    """Says one line and notes the span it was asked in."""

    name = "watching"

    def __init__(self, model: str | None = "watched") -> None:
        self.spans: list[SpanContext] = []
        self.model = model

    def run(
        self, spec: AgentSpec, messages: Sequence[Message], tools: Sequence[Capability]
    ) -> Turn:
        """Answer, noting the current span."""
        del messages, tools
        self.spans.append(trace.get_current_span().get_span_context())
        return Turn(f"{spec.name} here.", model=self.model, usage=Usage(5, 3))


def _watched(backend: Watching) -> Any:
    def loader(path: Path) -> Agent:
        return agent_from(load(path).spec, using=backend)

    return loader


@pytest.fixture
def spans() -> Iterator[tuple[trace.Tracer, InMemorySpanExporter]]:
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    yield provider.get_tracer("test"), exporter
    provider.shutdown()


def _hex(value: str, length: int) -> bool:
    return len(value) == length and int(value, 16) != 0


def test_without_an_sdk_the_moot_makes_its_own_ids(hello: Path, tmp_path: Path) -> None:
    transcript = Transcript(tmp_path / "t.jsonl")
    outcome = run(read_moot(hello), transcript, turns=3)
    records = list(transcript)
    assert _hex(outcome.trace_id, 32)
    assert {r.trace_id for r in records} == {outcome.trace_id}
    assert all(_hex(r.span_id, 16) for r in records)
    assert len({r.span_id for r in records}) == 3


def test_each_moot_is_a_trace_of_its_own(hello: Path, tmp_path: Path) -> None:
    first = run(read_moot(hello), Transcript(tmp_path / "a.jsonl"), turns=1)
    second = run(read_moot(hello), Transcript(tmp_path / "b.jsonl"), turns=1)
    assert first.trace_id != second.trace_id


def test_a_moot_held_inside_a_span_joins_its_trace(hello: Path, tmp_path: Path) -> None:
    transcript = Transcript(tmp_path / "t.jsonl")
    with trace.use_span(NonRecordingSpan(CALLER)):
        outcome = run(read_moot(hello), transcript, turns=3)
    records = list(transcript)
    assert outcome.trace_id == trace.format_trace_id(CALLER.trace_id)
    assert {r.trace_id for r in records} == {outcome.trace_id}
    assert trace.format_span_id(CALLER.span_id) not in {r.span_id for r in records}
    assert len({r.span_id for r in records}) == 3


def test_each_agent_speaks_inside_its_turns_span(hello: Path, tmp_path: Path) -> None:
    backend = Watching()
    transcript = Transcript(tmp_path / "t.jsonl")
    run(read_moot(hello), transcript, load=_watched(backend), turns=3)
    assert [
        (trace.format_trace_id(s.trace_id), trace.format_span_id(s.span_id)) for s in backend.spans
    ] == [(r.trace_id, r.span_id) for r in transcript]


def test_with_an_sdk_the_spans_are_real(
    hello: Path, tmp_path: Path, spans: tuple[trace.Tracer, InMemorySpanExporter]
) -> None:
    tracer, exporter = spans
    backend = Watching()
    transcript = Transcript(tmp_path / "t.jsonl")
    outcome = run(read_moot(hello), transcript, load=_watched(backend), turns=3, tracer=tracer)
    finished: Sequence[ReadableSpan] = exporter.get_finished_spans()
    moot = next(s for s in finished if s.name == "moot hello")
    turns = [s for s in finished if s is not moot]
    assert trace.format_trace_id(moot.context.trace_id) == outcome.trace_id
    assert [s.name for s in turns] == ["turn 1", "turn 2", "turn 3"]
    assert all(s.parent is not None and s.parent.span_id == moot.context.span_id for s in turns)
    assert [trace.format_span_id(s.context.span_id) for s in turns] == [
        r.span_id for r in transcript
    ]
    first = turns[0].attributes or {}
    assert first["council_of_the_wise.turn"] == 1
    assert first["council_of_the_wise.speaker"] == "greeter"
    assert first["gen_ai.request.model"] == "watched"
    assert (first["gen_ai.usage.input_tokens"], first["gen_ai.usage.output_tokens"]) == (5, 3)
    assert (moot.attributes or {})["council_of_the_wise.moot"] == "hello"


def test_a_turn_with_no_model_names_none(
    hello: Path, tmp_path: Path, spans: tuple[trace.Tracer, InMemorySpanExporter]
) -> None:
    tracer, exporter = spans
    load = _watched(Watching(model=None))
    run(read_moot(hello), Transcript(tmp_path / "t.jsonl"), load=load, turns=1, tracer=tracer)
    turn = next(s for s in exporter.get_finished_spans() if s.name == "turn 1")
    assert "gen_ai.request.model" not in (turn.attributes or {})


def test_a_failed_turns_span_says_why(
    hello: Path, tmp_path: Path, spans: tuple[trace.Tracer, InMemorySpanExporter]
) -> None:
    tracer, exporter = spans
    run(read_moot(hello), Transcript(tmp_path / "t.jsonl"), load=failing_loader, tracer=tracer)
    turn = next(s for s in exporter.get_finished_spans() if s.name == "turn 1")
    assert turn.status.status_code is StatusCode.ERROR
    assert turn.status.description == "RuntimeError: greeter is out of order"
    [event] = turn.events
    assert event.name == "exception"
    assert (event.attributes or {})["exception.type"] == "RuntimeError"


def test_a_turn_that_costs_a_seat_says_so(
    hello: Path, tmp_path: Path, spans: tuple[trace.Tracer, InMemorySpanExporter]
) -> None:
    tracer, exporter = spans
    spec = replace(read_moot(hello), on_error="continue", failures_in_a_row=1)
    run(spec, Transcript(tmp_path / "t.jsonl"), load=failing_loader, tracer=tracer)
    finished = exporter.get_finished_spans()
    turn = next(s for s in finished if s.name == "turn 1")
    assert dict(turn.attributes or {})["council_of_the_wise.unseated"] is True
    moot = next(s for s in finished if s.name == "moot hello")
    assert moot.status.status_code is StatusCode.ERROR
    assert moot.status.description == "stopped with every seat lost"
    assert dict(moot.attributes or {})["council_of_the_wise.stopped_by"] == "failures"
    assert dict(moot.attributes or {})["council_of_the_wise.unseated"] == (
        "greeter",
        "skeptic",
        "bard",
    )


def test_a_moot_stopped_by_a_failure_says_so(
    hello: Path, tmp_path: Path, spans: tuple[trace.Tracer, InMemorySpanExporter]
) -> None:
    tracer, exporter = spans
    run(read_moot(hello), Transcript(tmp_path / "t.jsonl"), load=failing_loader, tracer=tracer)
    moot = next(s for s in exporter.get_finished_spans() if s.name == "moot hello")
    assert moot.status.status_code is StatusCode.ERROR
    attributes = moot.attributes or {}
    assert attributes["council_of_the_wise.stopped_by"] == "error"
    assert (attributes["council_of_the_wise.turns"], attributes["council_of_the_wise.failed"]) == (
        1,
        1,
    )


def test_a_moot_that_ends_well_says_how(
    hello: Path, tmp_path: Path, spans: tuple[trace.Tracer, InMemorySpanExporter]
) -> None:
    tracer, exporter = spans
    run(read_moot(hello), Transcript(tmp_path / "t.jsonl"), turns=2, tracer=tracer)
    moot = next(s for s in exporter.get_finished_spans() if s.name == "moot hello")
    assert moot.status.status_code is StatusCode.UNSET
    assert (moot.attributes or {})["council_of_the_wise.stopped_by"] == "turns"


def test_a_moot_inside_a_sampled_span_keeps_it_sampled(hello: Path, tmp_path: Path) -> None:
    caller = SpanContext(
        CALLER.trace_id,
        CALLER.span_id,
        is_remote=True,
        trace_flags=TraceFlags(TraceFlags.SAMPLED),
        trace_state=TraceState([("vendor", "kept")]),
    )
    backend = Watching()
    with trace.use_span(NonRecordingSpan(caller)):
        run(read_moot(hello), Transcript(tmp_path / "t.jsonl"), load=_watched(backend), turns=2)
    assert all(s.trace_flags.sampled for s in backend.spans)
    assert all(s.trace_state == caller.trace_state for s in backend.spans)


def test_a_moot_with_no_caller_makes_up_sampled_ids(hello: Path, tmp_path: Path) -> None:
    backend = Watching()
    run(read_moot(hello), Transcript(tmp_path / "t.jsonl"), load=_watched(backend), turns=2)
    assert backend.spans
    assert all(s.trace_flags.sampled for s in backend.spans)


def test_a_moot_inside_an_unsampled_span_keeps_it_unsampled(hello: Path, tmp_path: Path) -> None:
    backend = Watching()
    with trace.use_span(NonRecordingSpan(CALLER)):
        run(read_moot(hello), Transcript(tmp_path / "t.jsonl"), load=_watched(backend), turns=2)
    assert backend.spans
    assert not any(s.trace_flags.sampled for s in backend.spans)


PARENT_TRACE = "ab" * 16
PARENT_SPAN = "cd" * 8


def test_the_command_starts_inside_the_trace_its_environment_names(
    hello: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TRACEPARENT", f"00-{PARENT_TRACE}-{PARENT_SPAN}-01")
    out = tmp_path / "t.jsonl"
    assert main(["run", str(hello), "--transcript", str(out), "--turns", "2", "--quiet"]) == 0
    records = list(Transcript(out))
    assert {r.trace_id for r in records} == {PARENT_TRACE}
    assert PARENT_SPAN not in {r.span_id for r in records}


@pytest.mark.parametrize(
    "given",
    ["not a trace", f"00-{PARENT_TRACE}-{PARENT_SPAN}", f"ff-{PARENT_TRACE}-{PARENT_SPAN}-01"],
)
def test_a_traceparent_that_isnt_one_is_ignored(
    hello: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, given: str
) -> None:
    monkeypatch.setenv("TRACEPARENT", given)
    out = tmp_path / "t.jsonl"
    assert main(["run", str(hello), "--transcript", str(out), "--turns", "1", "--quiet"]) == 0
    [record] = Transcript(out)
    assert _hex(record.trace_id, 32)
    assert record.trace_id != PARENT_TRACE


def test_the_command_keeps_a_callers_span(hello: Path, tmp_path: Path) -> None:
    out = tmp_path / "t.jsonl"
    with trace.use_span(NonRecordingSpan(CALLER)):
        assert main(["run", str(hello), "--transcript", str(out), "--turns", "1", "--quiet"]) == 0
    [record] = Transcript(out)
    assert record.trace_id == trace.format_trace_id(CALLER.trace_id)


def test_a_callers_span_comes_before_traceparent(
    hello: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TRACEPARENT", f"00-{PARENT_TRACE}-{PARENT_SPAN}-01")
    out = tmp_path / "t.jsonl"
    with trace.use_span(NonRecordingSpan(CALLER)):
        assert main(["run", str(hello), "--transcript", str(out), "--turns", "1", "--quiet"]) == 0
    [record] = Transcript(out)
    assert record.trace_id == trace.format_trace_id(CALLER.trace_id)


def test_the_environments_trace_state_comes_too(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TRACEPARENT", f"00-{PARENT_TRACE}-{PARENT_SPAN}-01")
    monkeypatch.setenv("TRACESTATE", "vendor=kept")
    monkeypatch.setenv("BAGGAGE", "tenant=acme")  # not a trace, and no backend passes it on
    context = started_in()
    parent = trace.get_current_span(context).get_span_context()
    assert (trace.format_trace_id(parent.trace_id), parent.trace_flags.sampled) == (
        PARENT_TRACE,
        True,
    )
    assert parent.trace_state == TraceState([("vendor", "kept")])
    assert baggage.get_baggage("tenant", context) is None


def test_traceparent_is_read_as_w3c_whatever_the_propagators(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from opentelemetry import propagate
    from opentelemetry.propagators.composite import CompositePropagator

    monkeypatch.setattr(propagate, "get_global_textmap", lambda: CompositePropagator([]))
    monkeypatch.setenv("TRACEPARENT", f"00-{PARENT_TRACE}-{PARENT_SPAN}-01")
    parent = trace.get_current_span(started_in()).get_span_context()
    assert trace.format_trace_id(parent.trace_id) == PARENT_TRACE


def test_a_propagator_that_isnt_installed_doesnt_stop_the_command(
    hello: Path, tmp_path: Path
) -> None:
    out = tmp_path / "t.jsonl"
    env = {
        **os.environ,
        "OTEL_PROPAGATORS": "not-a-propagator",
        "TRACEPARENT": f"00-{PARENT_TRACE}-{PARENT_SPAN}-01",
    }
    for command in (["check"], ["run", "--turns", "1", "--quiet", "--transcript", str(out)]):
        done = subprocess.run(
            [sys.executable, "-m", "council_of_the_wise.cli", command[0], str(hello), *command[1:]],
            capture_output=True,
            text=True,
            env=env,
            timeout=60,
            check=False,
        )
        assert done.returncode == 0, done.stderr
    [record] = Transcript(out)
    assert record.trace_id == PARENT_TRACE


def test_an_unsampled_traceparent_is_followed_and_named(
    hello: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("TRACEPARENT", f"00-{PARENT_TRACE}-{PARENT_SPAN}-00")
    out = tmp_path / "t.jsonl"
    assert main(["run", str(hello), "--transcript", str(out), "--turns", "1", "--quiet"]) == 0
    [record] = Transcript(out)
    assert record.trace_id == PARENT_TRACE
    assert "TRACEPARENT names a trace that isn't sampled" in capsys.readouterr().err


def test_a_sampled_traceparent_says_nothing(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("TRACEPARENT", f"00-{PARENT_TRACE}-{PARENT_SPAN}-01")
    started_in()
    assert capsys.readouterr().err == ""


@pytest.mark.parametrize(
    ("sampler", "argument", "sampled"),
    [
        (None, None, True),
        ("parentbased_always_on", None, True),
        ("always_on", None, True),
        ("parentbased_always_off", None, False),
        ("always_off", None, False),
        ("parentbased_traceidratio", "0", False),
        ("traceidratio", "1", True),
        ("parentbased_traceidratio", "not a number", True),
        ("jaeger_remote", None, True),
    ],
)
def test_made_up_ids_are_sampled_as_the_environments_sampler_would(
    hello: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    sampler: str | None,
    argument: str | None,
    sampled: bool,
) -> None:
    if sampler is not None:
        monkeypatch.setenv("OTEL_TRACES_SAMPLER", sampler)
    if argument is not None:
        monkeypatch.setenv("OTEL_TRACES_SAMPLER_ARG", argument)
    backend = Watching()
    run(read_moot(hello), Transcript(tmp_path / "t.jsonl"), load=_watched(backend), turns=2)
    assert [s.trace_flags.sampled for s in backend.spans] == [sampled, sampled]


def test_a_ratio_samples_by_the_trace_ids_low_half(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OTEL_TRACES_SAMPLER", "parentbased_traceidratio")
    monkeypatch.setenv("OTEL_TRACES_SAMPLER_ARG", "0.5")
    assert root_sampled((0xFFFF << 64) | 1)
    assert not root_sampled((1 << 64) - 1)


@pytest.fixture
def program(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[TracerProvider]]:
    """The program's provider, as the command sets it: held here, not for the whole test run."""
    set_: list[TracerProvider] = []
    monkeypatch.setattr(trace, "set_tracer_provider", set_.append)
    monkeypatch.setattr(
        trace, "get_tracer_provider", lambda: set_[-1] if set_ else ProxyTracerProvider()
    )
    yield set_
    for provider in set_:
        provider.shutdown()


ENDPOINT = "OTEL_EXPORTER_OTLP_ENDPOINT"


@pytest.mark.usefixtures("program")
def test_nothing_is_sent_without_an_endpoint() -> None:
    with exporting() as tracer:
        assert tracer is None


@pytest.mark.usefixtures("program")
@pytest.mark.parametrize(
    "setting",
    [
        ("OTEL_SDK_DISABLED", "true"),
        ("OTEL_TRACES_EXPORTER", "none"),
        ("OTEL_TRACES_EXPORTER", "console"),
    ],
)
def test_nothing_is_sent_when_the_settings_say_not_to(
    monkeypatch: pytest.MonkeyPatch, setting: tuple[str, str]
) -> None:
    monkeypatch.setenv(ENDPOINT, "http://127.0.0.1:1")
    monkeypatch.setenv(*setting)
    with exporting() as tracer:
        assert tracer is None


def test_otlp_among_the_exporters_is_sent(
    monkeypatch: pytest.MonkeyPatch, program: list[TracerProvider]
) -> None:
    monkeypatch.setenv(ENDPOINT, "http://127.0.0.1:1")
    monkeypatch.setenv("OTEL_TRACES_EXPORTER", "console, otlp")
    with exporting() as tracer:
        assert tracer is not None
    assert len(program) == 1


@pytest.mark.usefixtures("program")
@pytest.mark.parametrize(
    "name", ["OTEL_EXPORTER_OTLP_PROTOCOL", "OTEL_EXPORTER_OTLP_TRACES_PROTOCOL"]
)
def test_a_protocol_it_does_not_speak_is_named(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], name: str
) -> None:
    monkeypatch.setenv(ENDPOINT, "http://127.0.0.1:4317")
    monkeypatch.setenv(name, "grpc")
    with exporting() as tracer:
        assert tracer is None
    assert f"{name} is grpc" in capsys.readouterr().err


def test_a_provider_already_set_is_left_alone(monkeypatch: pytest.MonkeyPatch) -> None:
    provider = TracerProvider()
    monkeypatch.setattr(trace, "get_tracer_provider", lambda: provider)
    monkeypatch.setenv(ENDPOINT, "http://127.0.0.1:1")
    with exporting() as tracer:
        assert tracer is None
    provider.shutdown()


@pytest.mark.usefixtures("program")
def test_without_the_extra_it_says_which(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setitem(sys.modules, "opentelemetry.exporter.otlp.proto.http.trace_exporter", None)
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT", "http://127.0.0.1:1/v1/traces")
    with exporting() as tracer:
        assert tracer is None
    assert "pip install 'council-of-the-wise[otel]'" in capsys.readouterr().err


class _Collector(BaseHTTPRequestHandler):
    """Keeps what's posted to it, as an OTLP collector over HTTP would take it."""

    received: list[tuple[str, bytes]] = []  # noqa: RUF012

    def do_POST(self) -> None:
        size = int(self.headers["Content-Length"])
        self.received.append((self.path, self.rfile.read(size)))
        self.send_response(200)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *args: object) -> None:
        del args


@pytest.fixture
def collector(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[tuple[str, bytes]]]:
    """A stand-in collector on localhost, named as the endpoint."""
    _Collector.received.clear()
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Collector)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv(ENDPOINT, f"http://127.0.0.1:{server.server_port}")
    yield _Collector.received
    server.shutdown()
    server.server_close()


def _traces(received: list[tuple[str, bytes]]) -> bytes:
    return b"".join(body for path, body in received if path == "/v1/traces")


@pytest.mark.enable_socket
@pytest.mark.allow_hosts(["127.0.0.1"])
@pytest.mark.parametrize(
    ("given", "service"), [(None, b"council-of-the-wise"), ("moots", b"moots")]
)
def test_the_command_sends_the_moots_spans_where_the_environment_says(
    hello: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    program: list[TracerProvider],
    collector: list[tuple[str, bytes]],
    given: str | None,
    service: bytes,
) -> None:
    if given is not None:
        monkeypatch.setenv("OTEL_SERVICE_NAME", given)
    out = tmp_path / "t.jsonl"
    assert main(["run", str(hello), "--transcript", str(out), "--turns", "2", "--quiet"]) == 0
    assert len(program) == 1  # so whatever else in the program speaks OpenTelemetry joins
    sent = _traces(collector)
    records = list(Transcript(out))
    assert bytes.fromhex(records[0].trace_id) in sent
    assert all(bytes.fromhex(r.span_id) in sent for r in records)
    assert service in sent  # the environment's name for the service, else council-of-the-wise
    assert (b"council-of-the-wise" in sent) == (given is None)


@pytest.mark.enable_socket
@pytest.mark.allow_hosts(["127.0.0.1"])
def test_every_run_in_the_program_is_sent(
    hello: Path,
    tmp_path: Path,
    program: list[TracerProvider],
    collector: list[tuple[str, bytes]],
) -> None:
    for name in ("a", "b"):
        out = str(tmp_path / f"{name}.jsonl")
        assert main(["run", str(hello), "--transcript", out, "--turns", "1", "--quiet"]) == 0
    assert len(program) == 1
    sent = _traces(collector)
    for name in ("a", "b"):
        [record] = Transcript(tmp_path / f"{name}.jsonl")
        assert bytes.fromhex(record.span_id) in sent


@pytest.mark.enable_socket
@pytest.mark.allow_hosts(["127.0.0.1"])
def test_the_command_sends_its_moot_under_the_trace_its_environment_names(
    hello: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    program: list[TracerProvider],
    collector: list[tuple[str, bytes]],
) -> None:
    monkeypatch.setenv("TRACEPARENT", f"00-{PARENT_TRACE}-{PARENT_SPAN}-01")
    out = tmp_path / "t.jsonl"
    assert main(["run", str(hello), "--transcript", str(out), "--turns", "1", "--quiet"]) == 0
    assert len(program) == 1
    sent = _traces(collector)
    [record] = Transcript(out)
    assert record.trace_id == PARENT_TRACE
    assert bytes.fromhex(PARENT_SPAN) in sent  # the moot's span names it as its parent


def test_a_resumed_moot_is_a_trace_of_its_own_linked_to_the_last_turn(
    hello: Path, tmp_path: Path, spans: tuple[trace.Tracer, InMemorySpanExporter]
) -> None:
    tracer, exporter = spans
    transcript = Transcript(tmp_path / "t.jsonl")
    first = run(read_moot(hello), transcript, turns=2, tracer=tracer)
    fresh = next(s for s in exporter.get_finished_spans() if s.name == "moot hello")
    assert "council_of_the_wise.resumed_after" not in (fresh.attributes or {})
    assert not fresh.links
    last = list(transcript)[-1]
    exporter.clear()
    second = run(read_moot(hello), transcript, turns=4, tracer=tracer)
    moot = next(s for s in exporter.get_finished_spans() if s.name == "moot hello")
    assert second.trace_id != first.trace_id
    assert (moot.attributes or {})["council_of_the_wise.resumed_after"] == 2
    assert (moot.attributes or {})["council_of_the_wise.turns"] == 2  # this run's, the trace's own
    assert (moot.attributes or {})["council_of_the_wise.failed"] == 0
    [link] = moot.links
    assert (
        trace.format_trace_id(link.context.trace_id),
        trace.format_span_id(link.context.span_id),
    ) == (last.trace_id, last.span_id)


@pytest.mark.parametrize("where", ["turn", "watch", "pace"])
def test_a_moot_stopped_on_request_is_no_error(
    hello: Path, tmp_path: Path, spans: tuple[trace.Tracer, InMemorySpanExporter], where: str
) -> None:
    tracer, exporter = spans
    transcript = Transcript(tmp_path / "t.jsonl")

    class Stopping:
        name = "stopping"

        def run(self, spec: object, messages: object, tools: object) -> Turn:
            del spec, messages, tools
            if where == "turn" and transcript.path.read_text(encoding="utf-8"):
                raise StopRequested
            return Turn("Said.")

    def stop(_: object) -> None:
        raise StopRequested

    outcome = run(
        read_moot(hello),
        transcript,
        load=lambda path: agent_from(load(path).spec, using=Stopping()),
        watch=stop if where == "watch" else None,
        sleep=stop,
        pace=1 if where == "pace" else 0,
        tracer=tracer,
    )
    assert (outcome.turns, outcome.failed, outcome.stopped_by) == (1, 0, "request")
    assert len(list(transcript)) == 1
    finished = exporter.get_finished_spans()
    assert all(s.status.status_code is not StatusCode.ERROR for s in finished)
    assert not any(s.events for s in finished)
    moot = next(s for s in finished if s.name == "moot hello")
    assert moot.attributes is not None
    assert moot.attributes["council_of_the_wise.turns"] == 1
    assert moot.attributes["council_of_the_wise.stopped_by"] == "request"
