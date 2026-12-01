# Security policy

## Reporting a vulnerability
Please **do not open a public issue**. Use GitHub's private vulnerability reporting
(Security tab → *Report a vulnerability*). You'll get an acknowledgement within 5 working days.

## Scope and intent
This is a **demo / reference environment** that shows end-to-end AI tracing. It handles mock data only, and it is designed
to be safe to run publicly **if you keep the controls below enabled**. Never point it at real customer data.

## Controls (see `docs/THREAT_MODEL.md` for the full mapping)
- **No secrets or environment values in the repo.** Config lives in git-ignored profiles / SSM; secrets in your OS keychain
  or SSM SecureString. gitleaks runs in a pre-commit hook and in CI over the full history.
- **Authentication:** the API requires an access code (constant-time comparison, fails closed).
- **Abuse and cost protection:** per-client rate limit, API Gateway throttling, Lambda reserved concurrency, request size
  limits, and a hard daily Bedrock budget at the AI gateway. The load generator is disabled by default.
- **Private AI gateway:** an IAM-authenticated Lambda Function URL; only the app's role can invoke it.
- **Least-privilege IAM:** each function can read only its own SSM prefix; the gateway can invoke only the configured models.
- **Web hardening:** strict CSP with per-request nonce, `nosniff`, `frame-ancestors 'none'`, HSTS, no CORS, no API docs exposed.
- **Supply chain:** hash-locked dependencies, `--frozen` installs, pip-audit and Dependabot, GitHub Actions pinned to commit SHAs,
  CodeQL, Bandit, Checkov, dependency review.

## Operator responsibilities
- Use a **service user or dedicated token owner** and least-privilege token scopes (documented in `docs/BRING_YOUR_OWN_ENVIRONMENT.md`).
- Rotate tokens regularly; re-run the wizard and `--push-aws`.
- Treat telemetry as data you disclose: prompts and answers are sent to your observability and evaluation backends.
  Set `OPENINFERENCE_HIDE_INPUTS=true` / `OPENINFERENCE_HIDE_OUTPUTS=true` if you use real prompts.
- Delete the stack (`sam delete`) when you are done.
