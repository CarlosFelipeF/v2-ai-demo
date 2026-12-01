"""One OpenTelemetry pipeline, two backends.

Spans are produced once (FastAPI server span, Strands agent/LLM/tool spans, httpx
client span to the AI gateway) and exported twice:

  * Dynatrace (OTLP/HTTP, Api-Token)  -> SRE / ops view, gen_ai.* semantic conventions
  * Arize AX  (OTLP/HTTP, space key)   -> AI engineering view, OpenInference attributes

The OpenInference Strands processor runs first and *adds* llm.* / openinference.*
attributes while keeping the original gen_ai.* ones, so both backends get what they
understand from the same span with the same trace and span IDs.
"""

from __future__ import annotations

import logging
import os

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

from src.common import settings
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

log = logging.getLogger(__name__)

_provider: TracerProvider | None = None


# --- Dynatrace sees each model call ONCE: from the AI gateway --------------------------------------------
# Both the agent framework and the gateway describe the same LLM call. If both reached Dynatrace's AI
# Observability, every request, token and dollar would be counted twice. So the Dynatrace copy of the app's
# spans keeps the agent/tool structure (names, durations, errors, agent and tool names) but drops model,
# provider, token-usage and message-content attributes. The unmodified spans still go to Arize, whose
# evaluations need the prompts, outputs and token counts.
_DT_DROP_PREFIXES = ("gen_ai.usage.", "gen_ai.request.", "gen_ai.response.", "gen_ai.system", "gen_ai.provider",
                     "gen_ai.input", "gen_ai.output", "gen_ai.prompt", "gen_ai.completion", "gen_ai.cost",
                     "llm.", "openinference.", "input.", "output.", "message.", "tool.parameters")


def _for_dynatrace(span: ReadableSpan) -> ReadableSpan:
    kept = {k: v for k, v in (span.attributes or {}).items() if not k.startswith(_DT_DROP_PREFIXES)}
    return ReadableSpan(
        name=span.name, context=span.context, parent=span.parent, resource=span.resource, attributes=kept,
        events=tuple(e for e in span.events if not e.name.startswith("gen_ai.")), links=span.links, kind=span.kind,
        status=span.status, start_time=span.start_time, end_time=span.end_time,
        instrumentation_scope=span.instrumentation_scope,
    )


class _DynatraceExporter(OTLPSpanExporter):
    def export(self, spans):  # type: ignore[override]
        return super().export([_for_dynatrace(s) for s in spans])


def _dynatrace_exporter() -> OTLPSpanExporter | None:
    s = settings.load()
    if not s.has("dt_ingest_token"):
        log.warning("Dynatrace export disabled (no dt_ingest_token for profile %s)", s.profile)
        return None
    return _DynatraceExporter(
        endpoint=s.dt_otlp_traces_url,
        headers={"Authorization": f"Api-Token {s.secret('dt_ingest_token')}"},
    )


def _arize_exporter() -> OTLPSpanExporter | None:
    s = settings.load()
    if not s.has("arize_api_key"):
        log.warning("Arize export disabled (no arize_api_key for profile %s)", s.profile)
        return None
    return OTLPSpanExporter(
        endpoint=s.arize_otlp_endpoint,
        headers={"authorization": s.secret("arize_api_key"), "arize-space-id": s.arize_space_id},
    )


def setup(service_name: str) -> TracerProvider:
    """Idempotent. Call once at import time of each entry point."""
    global _provider
    if _provider is not None:
        return _provider

    # Strands: put prompts/completions on span attributes (gen_ai latest conventions)
    os.environ.setdefault("OTEL_SEMCONV_STABILITY_OPT_IN", "gen_ai_latest_experimental")

    resource = Resource.create(
        {
            "service.name": service_name,
            "service.namespace": "ai-trace-demo",
            "deployment.environment": settings.load().deployment_env,
            # Arize routes spans to a project by this resource attribute
            "openinference.project.name": settings.load().arize_project_name,
        }
    )
    provider = TracerProvider(resource=resource)

    # 1) Enrich Strands spans with OpenInference attributes (must run before exporters)
    from openinference.instrumentation.strands_agents import StrandsAgentsToOpenInferenceProcessor

    provider.add_span_processor(StrandsAgentsToOpenInferenceProcessor())

    # 2) Fan out to both backends
    for exporter in (_dynatrace_exporter(), _arize_exporter()):
        if exporter is not None:
            provider.add_span_processor(BatchSpanProcessor(exporter, schedule_delay_millis=1000))

    trace.set_tracer_provider(provider)

    # httpx client spans + W3C traceparent injection on calls to the AI gateway
    from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor

    HTTPXClientInstrumentor().instrument()

    _provider = provider
    return provider


def flush(timeout_ms: int = 5000) -> None:
    """Lambda freezes the process after the response; flush before returning."""
    if _provider is not None:
        _provider.force_flush(timeout_ms)
