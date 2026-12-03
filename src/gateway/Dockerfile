# AI gateway (LiteLLM) as a Lambda container image, fronted by AWS Lambda Web Adapter.
# Built in AWS CodeBuild (no local Docker needed): see buildspec.yml.
# Pin the base image by digest in CI (Dependabot "docker" ecosystem keeps digests current).
FROM public.ecr.aws/docker/library/python:3.15-slim AS build
COPY --from=ghcr.io/astral-sh/uv:0.13.1 /uv /usr/local/bin/uv
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
COPY src/gateway/pyproject.toml src/gateway/uv.lock ./
# Installs exactly the locked, hash-verified versions; fails if the lock is out of date.
RUN uv sync --frozen --no-dev --no-install-project

FROM public.ecr.aws/docker/library/python:3.15-slim
COPY --from=public.ecr.aws/awsguru/aws-lambda-adapter:0.9.1 /lambda-adapter /opt/extensions/lambda-adapter
# Non-root, no shell login, read-only app tree
RUN useradd --system --uid 10001 --no-create-home --shell /usr/sbin/nologin app
WORKDIR /app
COPY --from=build /app/.venv /app/.venv
COPY src/__init__.py src/__init__.py
COPY src/common src/common
COPY src/gateway/config.yaml src/gateway/chaos_hook.py src/gateway/entrypoint.py src/gateway/
ENV PATH="/app/.venv/bin:$PATH" PYTHONPATH=/app:/app/src/gateway PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    AWS_LWA_PORT=8080 AWS_LWA_READINESS_CHECK_PATH=/health/liveliness RUNTIME=aws
# checkov:skip=CKV_DOCKER_2:AWS Lambda does not use Docker HEALTHCHECK; Lambda Web Adapter checks readiness itself.
USER 10001
CMD ["python", "-m", "src.gateway.entrypoint"]
