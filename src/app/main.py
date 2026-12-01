"""Claims assistant web app: serves the chat page and the /api/ask endpoint.

Runs locally with uvicorn and on AWS Lambda via Mangum (same code).
Trace flow: browser (OpenTelemetry JS, W3C traceparent; its spans come in via /api/otlp/v1/traces)
-> this FastAPI server span
-> Strands agent spans -> httpx span to the AI gateway (traceparent injected).
Security controls live in security.py.
"""

from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path

from src.common import settings

from . import telemetry

telemetry.setup(os.getenv("OTEL_SERVICE_NAME", "claims-app"))

import httpx2 as httpx  # noqa: E402
from fastapi import Depends, FastAPI, HTTPException, Request  # noqa: E402
from fastapi.responses import HTMLResponse, JSONResponse, Response  # noqa: E402
from opentelemetry import trace  # noqa: E402
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor  # noqa: E402
from pydantic import BaseModel, ConfigDict, Field, field_validator  # noqa: E402

from . import security  # noqa: E402
from .agent import build_agent  # noqa: E402

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("claims-app")

WEB_DIR = Path(__file__).resolve().parent.parent / "web"

# No interactive API docs / schema in a public deployment (reduces attack surface).
app = FastAPI(title="Claims Assistant", docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(security.SecurityMiddleware)


class Ask(BaseModel):
    model_config = ConfigDict(extra="forbid")  # unknown fields are rejected, not ignored

    question: str = Field(min_length=1, max_length=2000)
    session_id: str | None = None
    scenario: str | None = None  # set by the load generator; allow-listed pattern only

    @field_validator("session_id")
    @classmethod
    def _session(cls, v: str | None) -> str | None:
        if v is not None and not security.SESSION_RE.fullmatch(v):
            raise ValueError("invalid session_id")
        return v

    @field_validator("scenario")
    @classmethod
    def _scenario(cls, v: str | None) -> str | None:
        if v is not None and not security.SCENARIO_RE.fullmatch(v):
            raise ValueError("invalid scenario")
        return v


@app.get("/", response_class=HTMLResponse)
def index(request: Request) -> HTMLResponse:
    nonce = request.state.nonce
    html = (WEB_DIR / "index.html").read_text()
    # The RUM snippet comes from trusted operator config (never from a request); it still gets the CSP nonce.
    html = html.replace("<!--DT_RUM_SNIPPET-->", settings.load().dt_rum_snippet)
    return HTMLResponse(security.add_nonce(html, nonce))


@app.get("/healthz")
def healthz() -> dict:
    return {"ok": True}


@app.post("/api/ask", dependencies=[Depends(security.require_access_code), Depends(security.enforce_rate_limit)])
async def ask(body: Ask) -> JSONResponse:
    span = trace.get_current_span()
    span.set_attribute("app.session_id", body.session_id or "")
    span.set_attribute("app.scenario", body.scenario or "interactive")
    span.set_attribute("app.traffic", "synthetic" if body.scenario else "user")

    started = time.perf_counter()
    agent = None
    try:
        agent = build_agent()
        result = await agent.invoke_async(body.question)
        answer = str(result).strip()
    except Exception as exc:  # gateway down / chaos / budget cap / model error
        # Log the exception type only: messages can echo prompts or upstream details.
        log.error("agent failed: %s", type(exc).__name__)
        span.record_exception(exc)
        raise HTTPException(status_code=502, detail="The assistant is unavailable right now.") from None
    finally:
        if (client := getattr(agent, "gateway_client", None)) is not None:
            await client.close()
        telemetry.flush()

    ctx = span.get_span_context()
    return JSONResponse(
        {
            "answer": answer,
            "trace_id": format(ctx.trace_id, "032x"),
            "latency_ms": round((time.perf_counter() - started) * 1000),
        }
    )


@app.post("/api/otlp/v1/traces", dependencies=[Depends(security.require_access_code), Depends(security.enforce_rate_limit)])
async def browser_spans(request: Request) -> Response:
    """Browser spans go through here, so the Dynatrace token never reaches the page."""
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
        raise HTTPException(status_code=415, detail="JSON only.")
    raw = await request.body()
    if len(raw) > security.MAX_BODY_BYTES:
        raise HTTPException(status_code=413, detail="Request too large.")
    try:
        payload = json.loads(raw)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid JSON.") from None
    if not security.is_browser_trace_export(payload):
        raise HTTPException(status_code=400, detail="Unexpected trace payload.")
    s = settings.load()
    if not s.has("dt_ingest_token"):
        return Response(status_code=204)  # export is disabled for this profile
    body = security.browser_export_to_protobuf(payload)
    async with httpx.AsyncClient(timeout=5) as client:
        r = await client.post(
            s.dt_otlp_traces_url,
            content=body,
            headers={"Authorization": f"Api-Token {s.secret('dt_ingest_token')}", "Content-Type": "application/x-protobuf"},
        )
    return Response(status_code=202 if r.status_code < 300 else 502)


FastAPIInstrumentor.instrument_app(app, excluded_urls="healthz,api/otlp/v1/traces")

# AWS Lambda entry point
try:
    from mangum import Mangum

    handler = Mangum(app, lifespan="off")
except ImportError:  # pragma: no cover
    handler = None
