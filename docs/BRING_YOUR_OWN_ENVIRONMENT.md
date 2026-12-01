# Bring your own environment

This demo contains **no tenant, space, account or secret values**. You plug in yours as a *profile*.
A profile is one deployment target (a personal tenant, a shared team environment, a lab...).

| | Where it lives locally | Where it lives on AWS |
|---|---|---|
| **Config** (tenant URL, Arize space ID, region, models) | `config/profiles/<profile>.toml` (git-ignored) | SSM `String` under `/ai-trace-demo/<profile>/config/` |
| **Secrets** (tokens, API keys) | your OS keychain (`ai-trace-demo/<profile>`) | SSM `SecureString` under `/ai-trace-demo/<profile>/secret/` |

Real environment variables (`DT_APPS_URL`, `DT_INGEST_TOKEN`, ...) override both, which helps CI.
Rule: **never paste a secret into chat, a file in the repo, or a commit.** The wizard takes them via hidden prompts.

## What you need

### 1. Dynatrace tenant
Any SaaS tenant (`https://<tenant>.apps.dynatrace.com`). Create:

- **Ingest token** (Access tokens → Generate): `openTelemetryTrace.ingest`, `metrics.ingest`, `logs.ingest`. Nothing else.
- **Read-only platform token** (Account Management → Identity & access → Platform tokens; used only by `scripts/verify.py`):
  `storage:spans:read`, `storage:logs:read`, `storage:events:read`, `storage:metrics:read`, `storage:buckets:read`.
- **RUM web frontend** (optional, for the click-to-trace link): create a web frontend with manual injection, copy the
  `<script>` snippet, and turn on W3C `traceparent` propagation for your app origin (`http://127.0.0.1:8080` locally, your API
  Gateway domain on AWS).

### 2. Arize AX space
- Sign up at app.arize.com (free tier is enough), create a **Space**, note its **Space ID**.
- Create an API key in Arize and use the narrowest scope your plan offers. A **space-scoped** key is best. If your plan only offers a **user-level** key (the free tier did for the demo), that key can reach every space your user belongs to. Store it only in the keychain or SSM, and rotate it after the demo.
- The project (`arize_project_name`) is created on the first trace.

### 3. AWS account with Bedrock
- Enable model access in your region for Amazon Nova Lite and Anthropic Claude Haiku 4.5.
- Local runs: an AWS CLI profile that can only call `bedrock:InvokeModel*` on those models (`iam/local-bedrock-invoke.json`).
  Prefer IAM Identity Center (`aws configure sso`).

## Set up a profile

```bash
uv sync
uv run python -m scripts.configure --profile my-profile           # asks for config, hidden prompts for secrets
uv run python -m scripts.configure --profile my-profile --check   # tests every credential live
uv run python -m scripts.configure --profile my-profile --show    # config + masked secrets
```

## Run locally

```bash
export DEMO_PROFILE=my-profile AWS_PROFILE=<your-bedrock-cli-profile>
scripts/dev.sh up                           # gateway :4000 + app :8080
uv run python -m loadgen.run --once 20      # telemetry without clicking
uv run python -m scripts.verify --minutes 15
```

## Deploy to AWS (serverless)

```bash
uv run python -m scripts.configure --profile my-profile --push-aws --aws-profile <deployer-profile>
# then deploy the stack with ProfileName=my-profile (see README)
```

Resource names and the SSM path include the profile, so several profiles can live in one AWS account.

## Shared / team environments

Use a profile named for the environment (e.g. `team-shared`): tokens created for a **service user or dedicated token owner** (not a personal account),
its own Arize space, and its own SSM prefix. Rotate tokens by re-running the wizard and `--push-aws`.

## Guard rails

- `config/profiles/*.toml` and `samconfig.*.toml` are git-ignored; only `example.toml` is committed.
- `.gitleaks.toml` blocks real Dynatrace tokens, tenant URLs, tenant IDs and Arize space IDs. The pre-commit hook runs it:
  `gitleaks protect --staged --redact`.
