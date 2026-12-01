import asyncio

import httpx2 as httpx
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from src.app.gateway_client import TracedClient


def test_traceparent_is_sent_and_client_span_created():
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    trace.set_tracer_provider(provider)
    import src.app.gateway_client as gc

    gc._tracer = provider.get_tracer("test")
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["traceparent"] = request.headers.get("traceparent")
        return httpx.Response(200, json={"ok": True})

    async def run():
        async with TracedClient(transport=httpx.MockTransport(handler)) as c:
            with provider.get_tracer("t").start_as_current_span("parent") as parent:
                await c.post("http://gateway.invalid/v1/chat/completions", json={})
                return format(parent.get_span_context().trace_id, "032x")

    trace_id = asyncio.run(run())
    assert seen["traceparent"] and seen["traceparent"].split("-")[1] == trace_id  # same trace continues into the gateway
    client_spans = [s for s in exporter.get_finished_spans() if s.kind == trace.SpanKind.CLIENT]
    assert client_spans and client_spans[0].attributes["http.response.status_code"] == 200


def test_agent_reuses_one_client_for_both_model_calls_and_it_is_not_closed_by_strands(monkeypatch):
    """Regression: Strands closes client_args-built clients after each call; a pre-built client= is left open,
    so the tool call AND the final answer of one run can both use it."""
    from src.app import agent as agent_mod
    from src.common import settings

    for k, v in {"DT_APPS_URL": "https://demotenant.apps.dynatrace.com", "ARIZE_SPACE_ID": "s", "LITELLM_MASTER_KEY": "k"}.items():
        monkeypatch.setenv(k, v)
    settings.reset_cache()
    a1, a2 = agent_mod.build_agent(), agent_mod.build_agent()
    assert a1.gateway_client is not a2.gateway_client          # fresh per request
    assert a1.model._custom_client is a1.gateway_client         # handed to Strands as client=, which it will not close
    assert not a1.gateway_client.is_closed()
