"""Environment for the LiteLLM gateway process, derived from settings (single definition used by
scripts/env_export.py locally and src/gateway/entrypoint.py on AWS)."""

from __future__ import annotations

from src.common.settings import Settings


# Provider prefix of the LiteLLM model string -> the env var LiteLLM reads the API key from
PROVIDER_KEY_ENV = {"anthropic": "ANTHROPIC_API_KEY", "openai": "OPENAI_API_KEY", "azure": "AZURE_API_KEY",
                    "gemini": "GEMINI_API_KEY", "mistral": "MISTRAL_API_KEY", "groq": "GROQ_API_KEY"}


def gateway_env(s: Settings) -> dict[str, str]:
    env = _base_env(s)
    provider = s.primary_model.split("/", 1)[0]
    if provider in PROVIDER_KEY_ENV:
        env[PROVIDER_KEY_ENV[provider]] = s.secret("llm_api_key")  # fail early if it was never set
    return env


def _base_env(s: Settings) -> dict[str, str]:
    return {
        "DEMO_PROFILE": s.profile,
        "AWS_REGION": s.aws_region,
        "AWS_REGION_NAME": s.aws_region,
        "LITELLM_PRIMARY_MODEL": s.primary_model,
        "LITELLM_FALLBACK_MODEL": s.fallback_model,
        "LITELLM_MASTER_KEY": s.secret("litellm_master_key"),
        "LITELLM_MAX_BUDGET": str(s.gateway_daily_budget_usd),
        # LiteLLM -> Dynatrace (OTel integration continues the incoming W3C traceparent)
        "OTEL_EXPORTER": "otlp_http",
        "OTEL_ENDPOINT": s.dt_otlp_traces_url,
        "OTEL_HEADERS": f"Authorization=Api-Token {s.secret('dt_ingest_token')}",
        "OTEL_SERVICE_NAME": "ai-gateway",
        "OTEL_ENVIRONMENT_NAME": s.deployment_env,
        # GenAI metrics (token usage, cost, duration) feed Dynatrace's AI Observability tiles.
        # Dynatrace's OTLP ingest accepts only DELTA temporality for histograms; cumulative ones are dropped.
        "LITELLM_OTEL_INTEGRATION_ENABLE_METRICS": "true",
        "OTEL_EXPORTER_OTLP_METRICS_TEMPORALITY_PREFERENCE": "delta",
        # Reduce attack surface / phone-home: no Swagger/ReDoc, no admin UI, no telemetry
        "NO_DOCS": "True",
        "NO_REDOC": "True",
        "DISABLE_ADMIN_UI": "True",
        "LITELLM_TELEMETRY": "False",
    }
