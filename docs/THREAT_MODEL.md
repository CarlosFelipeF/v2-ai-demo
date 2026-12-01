# Threat model

**Assets:** the operator's cloud bill and Bedrock quota; observability tokens and API keys; the integrity of telemetry;
the reputation of whoever hosts a public deployment.
**Actors:** anonymous internet users, a malicious prompt author, someone who clones the repo, a compromised dependency.
**Trust boundaries:** browser ⇄ API Gateway ⇄ app Lambda ⇄ (SigV4) AI gateway Lambda ⇄ Bedrock; app/gateway ⇄ Dynatrace and Arize.

## OWASP mapping

| Risk | Where it applies | Control | Where |
|---|---|---|---|
| **API1 Broken object auth / A01 Access control** | `/api/ask` is the only action | Access code required, constant-time compare, fails closed; gateway callable only by the app's IAM role | `src/app/security.py`, `template.yaml` |
| **API2 / A07 Authentication failures** | shared access code | 401 + `WWW-Authenticate`; code stored in SSM SecureString / keychain; rotate via wizard | `scripts/configure.py` |
| **API3 Property-level / A03 Injection** | request body | Pydantic strict schema, `extra="forbid"`, length caps, allow-list regex for ids; no SQL/shell/file/URL sinks | `src/app/main.py` |
| **API4 / LLM10 Unbounded consumption** | paid model calls | request size cap, token bucket, API throttling, reserved concurrency, `max_tokens`, gateway timeout, **daily budget cap** | `security.py`, `template.yaml`, `config.yaml` |
| **API7 / A05 Misconfiguration** | web surface | CSP + nonce, nosniff, frame-ancestors none, HSTS, no CORS, docs/OpenAPI disabled, gateway docs/UI disabled | `security.py`, `gateway_env.py` |
| **A02 Cryptographic failures** | secrets, transport | no plaintext secrets at rest; HTTPS only (API Gateway); TLS verification on for all clients | settings, SAM |
| **A04 Insecure design** | cost-abuse, tenancy | profiles isolate environments and SSM prefixes; private gateway; load generator off by default | `settings.py`, `template.yaml` |
| **A06 Vulnerable components / LLM03 Supply chain** | Python deps, base image, CI actions | hash-locked `uv.lock`, `--require-hashes` Lambda build, pip-audit, Dependabot, SHA-pinned actions, dependency review | `Makefile`, `.github/` |
| **A08 Integrity failures** | CI/CD | read-only default `GITHUB_TOKEN`, no `pull_request_target`, `persist-credentials: false`, CODEOWNERS | `.github/` |
| **A09 Logging failures** | audit trail | API Gateway access logs, 7-day retention; exceptions logged by type only, never prompt or secret content | `main.py`, `template.yaml` |
| **A10 SSRF** | outbound calls | no user-controlled URLs anywhere; endpoints come from operator config | n/a |
| **LLM01 Prompt injection** | chat input | untrusted input only reaches a model with **read-only mock tools**, no network/file tools; strict system prompt; output rendered as text (`textContent`), never as HTML; evals include an injection case | `agent.py`, `index.html`, `loadgen/scenarios.yaml` |
| **LLM02 Sensitive info disclosure** | telemetry | demo uses mock data only; content capture can be disabled with `OPENINFERENCE_HIDE_*`; system prompt forbids revealing instructions | `SECURITY.md` |
| **LLM05 Improper output handling** | UI | `textContent` rendering + CSP (no inline handlers, nonce'd scripts) | `index.html`, `security.py` |
| **LLM06 Excessive agency** | agent tools | two read-only functions over in-memory data; no write, send or execute capability | `agent.py` |
| **LLM07 System prompt leakage** | prompt | no secrets in prompts; prompt is not security-sensitive by design | `agent.py` |

## Residual risks (accepted, documented)
- A shared access code is weaker than per-user identity. If you need real users, front the API with Amazon Cognito or put it behind SSO.
- Prompt injection cannot be fully prevented; the design limits its **impact** (no sensitive data or powerful tools).
- Telemetry vendors receive prompts and answers. Use mock data, or hide content (see `SECURITY.md`).
- Lambda is not in a VPC (it must reach SaaS backends); network egress is not restricted beyond IAM.
