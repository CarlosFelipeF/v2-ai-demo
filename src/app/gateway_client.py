"""HTTP client used by the LLM SDK to reach the AI gateway.

Why this exists: recent OpenAI SDK versions use `httpx2`, which the OpenTelemetry httpx instrumentation
does not cover. Without this client the call to the gateway is invisible to tracing and, worse, carries no
W3C `traceparent` header, so the trace silently breaks at the gateway: exactly the failure this demo is about.

TracedClient: creates a CLIENT span around every request and injects `traceparent` (and `tracestate`).
Optionally signs requests with AWS SigV4 (service "lambda") for the IAM-protected gateway Function URL.
"""

from __future__ import annotations

import httpx2 as httpx
from opentelemetry import propagate, trace
from opentelemetry.trace import SpanKind, Status, StatusCode

from .sigv4 import LambdaUrlSigV4

_tracer = trace.get_tracer("ai-gateway-client")


class TracedClient(httpx.AsyncClient):
    async def send(self, request: httpx.Request, **kwargs) -> httpx.Response:
        url = request.url
        with _tracer.start_as_current_span(
            f"{request.method} {url.path}",
            kind=SpanKind.CLIENT,
            attributes={
                "http.request.method": request.method,
                "server.address": url.host,
                "server.port": url.port or (443 if url.scheme == "https" else 80),
                "url.full": f"{url.scheme}://{url.netloc.decode()}{url.path}",  # no query string, no credentials
                "peer.service": "ai-gateway",
            },
        ) as span:
            propagate.inject(request.headers)  # traceparent: the gateway continues THIS trace
            response = await super().send(request, **kwargs)
            span.set_attribute("http.response.status_code", response.status_code)
            if response.status_code >= 500:
                span.set_status(Status(StatusCode.ERROR, f"HTTP {response.status_code}"))
            return response


def make_client(region: str | None = None, sign_with_sigv4: bool = False) -> TracedClient:
    auth = LambdaUrlSigV4(region) if sign_with_sigv4 and region else None
    return TracedClient(auth=auth, timeout=45.0)
