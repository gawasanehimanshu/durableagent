"""One OpenTelemetry span per finished activity attempt, written as JSON lines.

A step killed by a crash never ends its span, so it is missing from the file.
The retry that follows shows up as a normal span.
"""
import contextlib
import os

from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import ConsoleSpanExporter, SimpleSpanProcessor
from opentelemetry.sdk.trace.sampling import ALWAYS_ON

_tracer = None


def _get_tracer():
    global _tracer
    if _tracer is None:
        out = open(os.environ.get("DA_TRACE", "traces.jsonl"), "a")
        # The scheduler can pass down a "do not sample" parent. Record every step anyway.
        provider = TracerProvider(sampler=ALWAYS_ON)
        provider.add_span_processor(SimpleSpanProcessor(ConsoleSpanExporter(
            out=out, formatter=lambda span: span.to_json(indent=None) + "\n")))
        _tracer = provider.get_tracer("durableagent")
    return _tracer


@contextlib.contextmanager
def step(name, ctx, claim):
    """Time one step. Records ids only, never payee or amount."""
    with _get_tracer().start_as_current_span(name) as span:
        span.set_attribute("workflow.instance_id", ctx.orchestration_id)
        span.set_attribute("claim.id", claim["id"])
        yield span
