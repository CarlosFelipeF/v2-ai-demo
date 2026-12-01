# AI trace demo: one request, end to end

A small, reusable environment that traces **one AI request** from a browser click through an app, an agent, an
**AI gateway** (LiteLLM) and Amazon Bedrock as a **single OpenTelemetry trace**, and sends it to both
**Dynatrace** (operations view: latency, errors, tokens, cost, problems) and **Arize AX** (AI engineering view:
agent graph, LLM-as-judge evals).

```
Browser (RUM) -> API Gateway -> app Lambda (Strands agent) -> AI gateway (LiteLLM, private) -> Bedrock
                        \________________ OpenTelemetry + OpenInference ________________/ -> Dynatrace + Arize
```

Everything environment-specific (tenant, space, account, tokens) is a **profile**: nothing is hardcoded.

## Quick start
1. Create the credentials listed in [`docs/BRING_YOUR_OWN_ENVIRONMENT.md`](docs/BRING_YOUR_OWN_ENVIRONMENT.md).
2. `uv sync && uv run python -m scripts.configure --profile my-profile` (secrets go to your OS keychain).
3. `DEMO_PROFILE=my-profile scripts/dev.sh up`, then `uv run python -m loadgen.run --once 20`.
4. Check the trace: `uv run python -m scripts.verify`.
5. Deploy to AWS: `docs/BRING_YOUR_OWN_ENVIRONMENT.md` → *Deploy to AWS*.

Presenting it? See [`docs/DEMO_GUIDE.md`](docs/DEMO_GUIDE.md). Running it publicly? Read [`SECURITY.md`](SECURITY.md)
and [`docs/THREAT_MODEL.md`](docs/THREAT_MODEL.md) first.

## Layout
`src/app` the claims assistant · `src/gateway` LiteLLM gateway + chaos hook · `loadgen` traffic generators ·
`evals` LLM-as-judge · `template.yaml` SAM stack · `scripts` wizard, runners, verification · `tests`.

## Contributing / license
Apache-2.0 (see `LICENSE`). Run `uv run pytest` and the pre-commit hook (`ln -sf ../../scripts/precommit.sh .git/hooks/pre-commit`).
Never commit secrets, tenant IDs or real prompts.
