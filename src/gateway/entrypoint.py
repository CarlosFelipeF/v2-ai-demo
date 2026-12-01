"""Container entrypoint for the AI gateway on AWS Lambda.

Loads the profile (config + secrets) from SSM, puts the values into this process's environment only,
then replaces itself with the LiteLLM proxy (listening where Lambda Web Adapter expects it).
"""

import os
import sys

from src.common import settings
from src.common.gateway_env import gateway_env

os.environ.update(gateway_env(settings.load()))
os.environ["CHAOS_SSM_PARAM"] = f"{settings.SSM_ROOT}/{os.environ['DEMO_PROFILE']}/chaos"
port = os.environ.get("AWS_LWA_PORT", "8080")
os.execv("/app/.venv/bin/litellm", ["/app/.venv/bin/litellm", "--config", "/app/src/gateway/config.yaml", "--host", "127.0.0.1", "--port", port])  # nosec B606 - fixed absolute path, no user input
sys.exit(1)
