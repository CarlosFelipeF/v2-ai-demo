from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from src.app.telemetry import _for_dynatrace


def _span(attrs):
    exp = InMemorySpanExporter()
    prov = TracerProvider()
    prov.add_span_processor(SimpleSpanProcessor(exp))
    with prov.get_tracer("t").start_as_current_span("chat", attributes=attrs):
        pass
    return exp.get_finished_spans()[0]


def test_dynatrace_copy_drops_model_call_attributes_but_keeps_structure():
    original = _span({
        "gen_ai.operation.name": "chat", "gen_ai.agent.name": "claims-assistant", "app.scenario": "storm",
        "gen_ai.request.model": "claims-llm", "gen_ai.usage.input_tokens": 340, "gen_ai.usage.output_tokens": 63,
        "gen_ai.system": "strands-agents", "llm.token_count.total": 403, "openinference.span.kind": "LLM",
        "input.value": "secret prompt", "output.value": "answer",
    })
    out = _for_dynatrace(original)
    assert out.name == original.name and out.context.trace_id == original.context.trace_id
    assert out.start_time == original.start_time and out.end_time == original.end_time
    assert dict(out.attributes) == {"gen_ai.operation.name": "chat", "gen_ai.agent.name": "claims-assistant", "app.scenario": "storm"}
    assert "gen_ai.usage.input_tokens" in original.attributes  # the original (Arize's copy) is untouched
