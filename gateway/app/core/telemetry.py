from __future__ import annotations

import os
from contextlib import contextmanager

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, ConsoleSpanExporter, SimpleSpanProcessor

_provider: TracerProvider | None = None


def current_trace_id() -> str | None:
    span = trace.get_current_span()
    ctx = span.get_span_context() if span is not None else None
    if ctx is None or not ctx.is_valid:
        return None
    return format(ctx.trace_id, "032x")


def setup_tracer(service_name: str) -> None:
    global _provider
    if _provider is not None:
        return
    resource = Resource.create({"service.name": service_name})
    provider = TracerProvider(resource=resource)
    endpoint = os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT", "http://otel-collector:4318")
    try:
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

        exporter = OTLPSpanExporter(endpoint=f"{endpoint.rstrip('/')}/v1/traces")
        provider.add_span_processor(BatchSpanProcessor(exporter))
    except Exception:
        provider.add_span_processor(SimpleSpanProcessor(ConsoleSpanExporter()))
    trace.set_tracer_provider(provider)
    _provider = provider


def instrument_fastapi(app) -> None:
    setup_tracer("gateway")
    try:
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
        from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor

        FastAPIInstrumentor.instrument_app(app, excluded_urls="health,ready,metrics")
        HTTPXClientInstrumentor().instrument()
    except Exception:
        pass


@contextmanager
def node_span(name: str):
    tracer = trace.get_tracer("agentos.graph")
    with tracer.start_as_current_span(name) as span:
        span.set_attribute("agentos.node", name)
        yield span


def traced_node(name: str):
    def decorator(fn):
        async def wrapped(*args, **kwargs):
            with node_span(name):
                return await fn(*args, **kwargs)

        wrapped.__name__ = fn.__name__
        return wrapped

    return decorator
