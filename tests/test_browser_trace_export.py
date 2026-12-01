"""The /api/otlp route only accepts the browser's own spans; anything else is rejected."""

from src.app import security

TRACE = "0af7651916cd43dd8448eb211c80319c"
SPAN = "b7ad6b7169203331"


def export(name="ask.click", service="claims-browser", trace=TRACE, span=SPAN, spans=1):
    one = {"name": name, "traceId": trace, "spanId": span}
    return {
        "resourceSpans": [
            {
                "resource": {"attributes": [{"key": "service.name", "value": {"stringValue": service}}]},
                "scopeSpans": [{"spans": [dict(one) for _ in range(spans)]}],
            }
        ]
    }


def test_accepts_a_click_span():
    assert security.is_browser_trace_export(export())


def test_rejects_other_span_names_and_services():
    assert not security.is_browser_trace_export(export(name="db.query"))
    assert not security.is_browser_trace_export(export(service="claims-app"))


def test_rejects_bad_ids_and_shapes():
    assert not security.is_browser_trace_export(export(trace="xyz"))
    assert not security.is_browser_trace_export(export(span="short"))
    assert not security.is_browser_trace_export(["not", "a", "dict"])
    assert not security.is_browser_trace_export({"resourceSpans": "nope"})
    assert not security.is_browser_trace_export({"resourceSpans": []})


def test_limits_batch_size():
    assert not security.is_browser_trace_export(export(spans=security.MAX_BROWSER_SPANS + 1))


def test_converts_to_protobuf_with_original_ids():
    from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest

    payload = export()
    body = security.browser_export_to_protobuf(payload)
    message = ExportTraceServiceRequest()
    message.ParseFromString(body)
    span = message.resource_spans[0].scope_spans[0].spans[0]
    assert span.name == "ask.click"
    assert span.trace_id.hex() == TRACE
    assert span.span_id.hex() == SPAN
