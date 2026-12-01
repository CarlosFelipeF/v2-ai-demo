"""Claims assistant web app: serves the chat page and the /api/ask endpoint.

Runs locally with uvicorn and on AWS Lambda via Mangum (same code).
Trace flow: browser (Dynatrace RUM, W3C traceparent) -> this FastAPI server span
-> Strands agent spans -> httpx span to the AI gateway (traceparent injected).
Security controls live in security.py.
"""

from __future__ import annotations

import logging
import os
import time
from pathlib import Path

from src.common import settings

from . import telemetry

telemetry.setup(os.getenv("OTEL_SERVICE_NAME", "claims-app"))

from fastapi import Depends, FastAPI, HTTPException, Request  # noqa: E402
from fastapi.responses import HTMLResponse, JSONResponse  # noqa: E402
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


FastAPIInstrumentor.instrument_app(app, excluded_urls="healthz")

# AWS Lambda entry point
try:
    from mangum import Mangum

    handler = Mangum(app, lifespan="off")
except ImportError:  # pragma: no cover
    handler = None
