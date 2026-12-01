import os

import pytest

os.environ.setdefault("DT_APPS_URL", "https://demotenant.apps.dynatrace.com")
os.environ.setdefault("ARIZE_SPACE_ID", "space-x")
os.environ["DEMO_ACCESS_CODE"] = "correct-horse-battery"
os.environ["LITELLM_MASTER_KEY"] = "sk-test"

from fastapi.testclient import TestClient  # noqa: E402

from src.app import main, security  # noqa: E402
from src.common import settings  # noqa: E402

CODE = {"X-Access-Code": "correct-horse-battery"}


class FakeAgent:
    async def invoke_async(self, question):
        return f"echo: {question}"


@pytest.fixture()
def client(monkeypatch):
    settings.reset_cache()
    monkeypatch.setattr(main, "build_agent", lambda *a, **k: FakeAgent())
    monkeypatch.setattr(security, "limiter", security.TokenBucket(rate_per_min=60, burst=1000))
    monkeypatch.setattr(security, "enforce_rate_limit", security.enforce_rate_limit)
    return TestClient(main.app)


def test_requires_access_code(client):
    assert client.post("/api/ask", json={"question": "hi"}).status_code == 401
    assert client.post("/api/ask", json={"question": "hi"}, headers={"X-Access-Code": "nope"}).status_code == 401


def test_valid_request_ok_and_returns_trace_id(client):
    r = client.post("/api/ask", json={"question": "hi"}, headers=CODE)
    assert r.status_code == 200 and r.json()["answer"] == "echo: hi" and len(r.json()["trace_id"]) == 32


def test_fails_closed_without_configured_code(monkeypatch, client):
    monkeypatch.delenv("DEMO_ACCESS_CODE")
    settings.reset_cache()
    assert client.post("/api/ask", json={"question": "hi"}, headers={"X-Access-Code": ""}).status_code == 401
    monkeypatch.setenv("DEMO_ACCESS_CODE", "correct-horse-battery")
    settings.reset_cache()


@pytest.mark.parametrize("body", [
    {"question": ""},
    {"question": "x" * 2001},
    {"question": "hi", "evil": "field"},
    {"question": "hi", "session_id": "../../etc/passwd"},
    {"question": "hi", "scenario": "Robert'); DROP TABLE"},
    {"question": ["not", "a", "string"]},
])
def test_input_validation_rejects(client, body):
    assert client.post("/api/ask", json=body, headers=CODE).status_code == 422


def test_oversized_body_rejected(client):
    r = client.post("/api/ask", content=b"{" + b" " * 9000 + b"}", headers={**CODE, "Content-Type": "application/json"})
    assert r.status_code == 413


def test_security_headers_and_nonce(client):
    r = client.get("/")
    assert r.status_code == 200
    csp = r.headers["content-security-policy"]
    assert "default-src 'none'" in csp and "frame-ancestors 'none'" in csp and "'unsafe-eval'" not in csp
    nonce = csp.split("'nonce-")[1].split("'")[0]
    assert f'nonce="{nonce}"' in r.text
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["strict-transport-security"].startswith("max-age=")
    assert r.headers["cache-control"] == "no-store"


def test_nonce_differs_per_request(client):
    a = client.get("/").headers["content-security-policy"]
    b = client.get("/").headers["content-security-policy"]
    assert a != b


def test_no_docs_or_schema_exposed(client):
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(path).status_code == 404


def test_rate_limit(monkeypatch, client):
    monkeypatch.setattr(security, "limiter", security.TokenBucket(rate_per_min=1, burst=2))
    codes = [client.post("/api/ask", json={"question": "hi"}, headers=CODE).status_code for _ in range(4)]
    assert codes[:2] == [200, 200] and 429 in codes[2:]


def test_errors_do_not_leak_internals(monkeypatch, client):
    class Boom:
        async def invoke_async(self, q):
            raise RuntimeError("secret-internal-detail sk-live-123")

    monkeypatch.setattr(main, "build_agent", lambda *a, **k: Boom())
    r = client.post("/api/ask", json={"question": "hi"}, headers=CODE)
    assert r.status_code == 502 and "secret-internal-detail" not in r.text and "sk-live" not in r.text


def test_nonce_added_to_rum_snippet_scripts():
    html = '<script src="https://x.example/rum.js"></script><script nonce="keep">1</script>'
    out = security.add_nonce(html, "abc")
    assert out.count('nonce="abc"') == 1 and 'nonce="keep"' in out
