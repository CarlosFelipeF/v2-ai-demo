"""Single source of truth for environment-specific configuration and secrets.

A *profile* (DEMO_PROFILE, default "default") is one deployment target, e.g. a personal
tenant or a shared team environment. Nothing environment-specific lives in code or in git.

Resolution order, highest first:
  1. real environment variables (DT_APPS_URL, DT_INGEST_TOKEN, ...)  - CI, quick tests
  2. config:  config/profiles/<profile>.toml (git-ignored)   | AWS: SSM  /ai-trace-demo/<profile>/config/*
     secrets: OS keychain (service "ai-trace-demo/<profile>")   | AWS: SSM SecureString /ai-trace-demo/<profile>/secret/*

Runtime is "local" unless RUNTIME=aws (set by the SAM template).
Secret values are SecretStr: they never show up in repr, logs or tracebacks.
"""

from __future__ import annotations

import os
import re
import tomllib
from functools import lru_cache
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field, SecretStr, field_validator

SSM_ROOT = "/ai-trace-demo"
KEYRING_PREFIX = "ai-trace-demo"
REPO_ROOT = Path(__file__).resolve().parents[2]
PROFILE_DIR = REPO_ROOT / "config" / "profiles"

CONFIG_KEYS = (
    "dt_apps_url", "dt_env_url", "dt_rum_snippet",
    "arize_space_id", "arize_project_name", "arize_otlp_endpoint",
    "aws_region", "bedrock_model_primary", "bedrock_model_fallback", "llm_model_primary", "llm_model_fallback",
    "gateway_url", "app_url", "deployment_env", "gateway_daily_budget_usd",
)
SECRET_KEYS = ("dt_ingest_token", "dt_platform_token", "arize_api_key", "litellm_master_key", "demo_access_code", "llm_api_key")


def derive_dt_env_url(apps_url: str) -> str:
    """https://demotenant.apps.dynatrace.com -> https://demotenant.live.dynatrace.com
    https://demotenant.sprint.apps.dynatracelabs.com -> https://demotenant.sprint.dynatracelabs.com
    Anything else (managed, custom domains) must set dt_env_url explicitly."""
    u = apps_url.rstrip("/")
    if re.fullmatch(r"https://[a-z0-9-]+\.apps\.dynatrace\.com", u):
        return u.replace(".apps.", ".live.")
    if re.fullmatch(r"https://[a-z0-9-]+\.(sprint|dev)\.apps\.dynatracelabs\.com", u):
        return u.replace(".apps.", ".")
    raise ValueError(f"Cannot derive the environment URL from {apps_url!r}; set dt_env_url explicitly")


class Settings(BaseModel):
    profile: str
    runtime: str = "local"

    # --- config (not secret, but environment specific) ---
    dt_apps_url: str = Field(description="e.g. https://<tenant>.apps.dynatrace.com")
    dt_env_url: str | None = None
    dt_rum_snippet: str = ""
    arize_space_id: str
    arize_project_name: str = "ai-trace-demo"
    arize_otlp_endpoint: str = "https://otlp.arize.com/v1/traces"
    aws_region: str = "ap-southeast-2"
    bedrock_model_primary: str = "apac.amazon.nova-lite-v1:0"
    bedrock_model_fallback: str = "apac.anthropic.claude-haiku-4-5-20251001-v1:0"
    # Provider-agnostic: any LiteLLM model string, e.g. "anthropic/claude-haiku-4-5", "openai/gpt-4.1-mini",
    # "bedrock/converse/<id>". When unset, the Bedrock models above are used.
    llm_model_primary: str | None = None
    llm_model_fallback: str | None = None
    gateway_url: str = "http://127.0.0.1:4000"
    app_url: str = "http://127.0.0.1:8080"
    deployment_env: str = "local"
    gateway_daily_budget_usd: float = 1.0

    # --- secrets ---
    dt_ingest_token: SecretStr | None = None
    dt_platform_token: SecretStr | None = None
    arize_api_key: SecretStr | None = None
    litellm_master_key: SecretStr | None = None
    demo_access_code: SecretStr | None = None
    llm_api_key: SecretStr | None = None   # key for non-Bedrock providers (Bedrock uses AWS credentials)

    @field_validator("dt_apps_url", "dt_env_url", "gateway_url", "app_url")
    @classmethod
    def _strip_slash(cls, v: str | None) -> str | None:
        if v and not re.fullmatch(r"https?://[A-Za-z0-9.:_-]+/?", v):
            raise ValueError("must be a plain http(s) origin URL (a secret pasted here by mistake is refused)")
        return v.rstrip("/") if v else v

    @property
    def primary_model(self) -> str:
        return self.llm_model_primary or f"bedrock/converse/{self.bedrock_model_primary}"

    @property
    def fallback_model(self) -> str:
        return self.llm_model_fallback or (self.llm_model_primary and self.primary_model) or f"bedrock/converse/{self.bedrock_model_fallback}"

    @property
    def dt_base_url(self) -> str:
        return self.dt_env_url or derive_dt_env_url(self.dt_apps_url)

    @property
    def dt_otlp_traces_url(self) -> str:
        return f"{self.dt_base_url}/api/v2/otlp/v1/traces"

    def secret(self, name: str) -> str:
        """Plain-text secret for the moment it is handed to an SDK/header. Raises if missing."""
        value: SecretStr | None = getattr(self, name)
        if value is None:
            raise MissingSecret(name, self.profile)
        return value.get_secret_value()

    def has(self, name: str) -> bool:
        return getattr(self, name) is not None


class MissingSecret(RuntimeError):
    def __init__(self, name: str, profile: str):
        super().__init__(
            f"Secret '{name}' is not set for profile '{profile}'. "
            f"Run: uv run python -m scripts.configure --profile {profile}"
        )


# ----------------------------------------------------------------------------- loaders
def _load_toml(profile: str) -> dict[str, Any]:
    path = PROFILE_DIR / f"{profile}.toml"
    if not path.exists():
        return {}
    return tomllib.loads(path.read_text())


def _ssm_client():
    import boto3

    return boto3.client("ssm", region_name=os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION"))


def _load_ssm(profile: str) -> tuple[dict[str, str], dict[str, str]]:
    """One paginated GetParametersByPath for the whole profile (config + secrets)."""
    ssm, prefix = _ssm_client(), f"{SSM_ROOT}/{profile}"
    cfg: dict[str, str] = {}
    sec: dict[str, str] = {}
    for page in ssm.get_paginator("get_parameters_by_path").paginate(Path=prefix, Recursive=True, WithDecryption=True):
        for p in page["Parameters"]:
            kind, _, key = p["Name"][len(prefix) + 1:].partition("/")
            (cfg if kind == "config" else sec)[key] = p["Value"]
    return cfg, sec


def _keyring_get(profile: str, name: str) -> str | None:
    try:
        import keyring

        return keyring.get_password(f"{KEYRING_PREFIX}/{profile}", name)
    except Exception:  # no keychain backend (CI, containers): fall back to env vars only
        return None


@lru_cache(maxsize=4)
def load(profile: str | None = None) -> Settings:
    profile = profile or os.getenv("DEMO_PROFILE", "default")
    runtime = os.getenv("RUNTIME", "local")

    if runtime == "aws":
        cfg, sec = _load_ssm(profile)
    else:
        cfg, sec = _load_toml(profile), {}
        for name in SECRET_KEYS:
            if (v := _keyring_get(profile, name)):
                sec[name] = v

    data: dict[str, Any] = {"profile": profile, "runtime": runtime, **{k: v for k, v in cfg.items() if k in CONFIG_KEYS}}
    for k in CONFIG_KEYS:  # env overrides (DT_APPS_URL, ARIZE_SPACE_ID, ...)
        if (v := os.getenv(k.upper())):
            data[k] = v
    for k in SECRET_KEYS:
        if (v := os.getenv(k.upper()) or sec.get(k)):
            data[k] = v

    missing = [k for k in ("dt_apps_url", "arize_space_id") if not data.get(k)]
    if missing:
        raise RuntimeError(
            f"Profile '{profile}' is missing {missing}. Run: uv run python -m scripts.configure --profile {profile}"
        )
    return Settings(**data)


def reset_cache() -> None:
    load.cache_clear()
