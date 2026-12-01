"""Application-layer security controls (OWASP ASVS / API Security Top 10 / LLM Top 10).

* Authentication   : shared access code, constant-time compare, fail closed        (API2)
* Resource limits  : request size cap + per-client token bucket                    (API4, LLM10)
* Input validation : strict allow-lists for every field                            (API3, LLM01)
* Headers          : CSP with per-request nonce, nosniff, frame-ancestors, HSTS... (ASVS V14)
The real throttle on AWS is API Gateway + Lambda concurrency; the in-process limiter is defence in depth.
"""

from __future__ import annotations

import hmac
import re
import secrets
import time
from collections import OrderedDict
from threading import Lock
from urllib.parse import urlparse

from fastapi import HTTPException, Request
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

from src.common import settings

MAX_BODY_BYTES = 8 * 1024
SESSION_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
SCENARIO_RE = re.compile(r"^[a-z0-9_]{1,40}$")
_SCRIPT_TAG = re.compile(r"<script(?![^>]*\bnonce=)", re.IGNORECASE)


# --------------------------------------------------------------------------- authentication
def require_access_code(request: Request) -> None:
    """FastAPI dependency. Fails closed: no configured code means no access."""
    expected = settings.load().secret("demo_access_code") if settings.load().has("demo_access_code") else ""
    supplied = request.headers.get("x-access-code", "")
    # compare_digest on equal-length digests avoids leaking length/prefix via timing
    ok = bool(expected) and hmac.compare_digest(
        hmac.new(b"ai-trace-demo", expected.encode(), "sha256").digest(), hmac.new(b"ai-trace-demo", supplied.encode(), "sha256").digest()
    )
    if not ok:
        raise HTTPException(status_code=401, detail="Access code required.", headers={"WWW-Authenticate": "AccessCode"})


# --------------------------------------------------------------------------- rate limiting
class TokenBucket:
    """Per-client token bucket, bounded memory (LRU of 4096 clients)."""

    def __init__(self, rate_per_min: float, burst: int):
        self.rate, self.burst = rate_per_min / 60.0, burst
        self._state: OrderedDict[str, tuple[float, float]] = OrderedDict()
        self._lock = Lock()

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        with self._lock:
            tokens, last = self._state.pop(key, (float(self.burst), now))
            tokens = min(self.burst, tokens + (now - last) * self.rate)
            allowed = tokens >= 1
            self._state[key] = (tokens - 1 if allowed else tokens, now)
            while len(self._state) > 4096:
                self._state.popitem(last=False)
            return allowed


limiter = TokenBucket(rate_per_min=20, burst=5)


def client_key(request: Request) -> str:
    # API Gateway sets the source IP in the request context; never trust a client-supplied X-Forwarded-For.
    ctx = request.scope.get("aws.event", {}).get("requestContext", {}).get("http", {})
    return ctx.get("sourceIp") or (request.client.host if request.client else "unknown")


def enforce_rate_limit(request: Request) -> None:
    if not limiter.allow(client_key(request)):
        raise HTTPException(status_code=429, detail="Too many requests.", headers={"Retry-After": "10"})


# --------------------------------------------------------------------------- headers + CSP
def csp(nonce: str) -> str:
    s = settings.load()
    dt_origin = "{0.scheme}://{0.netloc}".format(urlparse(s.dt_base_url))
    return "; ".join([
        "default-src 'none'",
        f"script-src 'nonce-{nonce}' 'strict-dynamic'",   # inline + the Dynatrace RUM loader, nothing else
        "style-src 'self' 'unsafe-inline'",               # small inline stylesheet; no script risk
        f"connect-src 'self' {dt_origin}",                # fetch to our API + Dynatrace RUM beacons
        "img-src 'self' data:",
        "base-uri 'none'", "form-action 'self'", "frame-ancestors 'none'", "object-src 'none'",
    ])


def add_nonce(html: str, nonce: str) -> str:
    return _SCRIPT_TAG.sub(f'<script nonce="{nonce}"', html)


# --------------------------------------------------------------------------- browser trace export
BROWSER_SPAN_NAMES = frozenset({"ask.click"})
MAX_BROWSER_SPANS = 20
_HEX32 = re.compile(r"^[0-9a-f]{32}$")
_HEX16 = re.compile(r"^[0-9a-f]{16}$")


def _list(value: object) -> list:
    return value if isinstance(value, list) else []


def _string_attr(attributes: object, key: str) -> object:
    for attr in _list(attributes):
        if isinstance(attr, dict) and attr.get("key") == key:
            value = attr.get("value")
            return value.get("stringValue") if isinstance(value, dict) else None
    return None


def is_browser_trace_export(payload: object) -> bool:
    """Accept only the browser's own spans: one service name, allow-listed span names, valid ids, a small batch."""
    if not isinstance(payload, dict):
        return False
    resource_spans = _list(payload.get("resourceSpans"))
    if not 1 <= len(resource_spans) <= 5:
        return False
    count = 0
    for rs in resource_spans:
        if not isinstance(rs, dict):
            return False
        if _string_attr((rs.get("resource") or {}).get("attributes") if isinstance(rs.get("resource"), dict) else None,
                        "service.name") != "claims-browser":
            return False
        for ss in _list(rs.get("scopeSpans")):
            for sp in _list(ss.get("spans") if isinstance(ss, dict) else None):
                count += 1
                if count > MAX_BROWSER_SPANS or not isinstance(sp, dict):
                    return False
                if sp.get("name") not in BROWSER_SPAN_NAMES:
                    return False
                if not _HEX32.match(str(sp.get("traceId", ""))) or not _HEX16.match(str(sp.get("spanId", ""))):
                    return False
                if sp.get("parentSpanId") and not _HEX16.match(str(sp["parentSpanId"])):
                    return False
    return count > 0


def browser_export_to_protobuf(payload: dict) -> bytes:
    """Convert a validated JSON export to OTLP protobuf. Dynatrace's OTLP endpoint rejects JSON (415)."""
    import base64

    from google.protobuf.json_format import ParseDict
    from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest

    for rs in payload["resourceSpans"]:
        for ss in rs.get("scopeSpans") or []:
            for sp in ss.get("spans") or []:
                # OTLP JSON carries ids as hex; protobuf's JSON mapping wants base64 for bytes fields.
                for key in ("traceId", "spanId", "parentSpanId"):
                    if sp.get(key):
                        sp[key] = base64.b64encode(bytes.fromhex(sp[key])).decode()
    message = ExportTraceServiceRequest()
    ParseDict(payload, message, ignore_unknown_fields=True)
    return message.SerializeToString()


class SecurityMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        declared = request.headers.get("content-length")
        if declared and (not declared.isdigit() or int(declared) > MAX_BODY_BYTES):
            return JSONResponse({"detail": "Request too large."}, status_code=413)
        request.state.nonce = secrets.token_urlsafe(16)
        response = await call_next(request)
        h = response.headers
        h["Content-Security-Policy"] = csp(request.state.nonce)
        h["X-Content-Type-Options"] = "nosniff"
        h["Referrer-Policy"] = "no-referrer"
        h["Permissions-Policy"] = "camera=(), microphone=(), geolocation=(), payment=()"
        h["Cross-Origin-Opener-Policy"] = "same-origin"
        h["Cross-Origin-Resource-Policy"] = "same-origin"
        h["Strict-Transport-Security"] = "max-age=63072000; includeSubDomains"
        h["Cache-Control"] = "no-store"
        if "server" in h:
            del h["server"]
        return response
