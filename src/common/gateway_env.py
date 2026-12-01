"""Environment for the LiteLLM gateway process, derived from settings (single definition used by
scripts/env_export.py locally and src/gateway/entrypoint.py on AWS)."""

from __future__ import annotations

from src.common.settings import Settings


def gateway_env(s: Settings) -> dict[str, str]:
    return {
        "DEMO_PROFILE": s.profile,
        "AWS_REGION": s.aws_region,
        "LITELLM_PRIMARY_MODEL": f"bedrock/converse/{s.bedrock_model_primary}",
        "LITELLM_FALLBACK_MODEL": f"bedrock/converse/{s.bedrock_model_fallback}",
        "LITELLM_MASTER_KEY": s.secret("litellm_master_key"),
        "LITELLM_MAX_BUDGET": str(s.gateway_daily_budget_usd),
        # LiteLLM -> Dynatrace (OTel integration continues the incoming W3C traceparent)
        "OTEL_EXPORTER": "otlp_http",
        "OTEL_ENDPOINT": s.dt_otlp_traces_url,
        "OTEL_HEADERS": f"Authorization=Api-Token {s.secret('dt_ingest_token')}",
        "OTEL_SERVICE_NAME": "ai-gateway",
        "OTEL_ENVIRONMENT_NAME": s.deployment_env,
        # Reduce attack surface / phone-home: no Swagger/ReDoc, no admin UI, no telemetry
        "NO_DOCS": "True",
        "NO_REDOC": "True",
        "DISABLE_ADMIN_UI": "True",
        "LITELLM_TELEMETRY": "False",
    }
