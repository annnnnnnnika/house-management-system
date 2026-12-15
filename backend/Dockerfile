# syntax=docker/dockerfile:1
FROM ghcr.io/astral-sh/uv:0.13.15 AS uv
FROM python:3.13-alpine AS base
RUN apk upgrade --no-cache && apk add --no-cache tzdata

FROM base AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_PYTHON_DOWNLOADS=never UV_LINK_MODE=copy
WORKDIR /app
COPY backend/pyproject.toml backend/uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --no-dev --no-install-project
COPY backend/src ./src
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --no-dev --no-editable

FROM base
RUN python -m pip uninstall -y pip
WORKDIR /app
COPY --from=build /app/.venv /app/.venv
COPY openapi.yaml ./openapi.yaml
ARG APP_VERSION=0.13.0
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 APP_VERSION=${APP_VERSION}
LABEL org.opencontainers.image.version=${APP_VERSION}
USER 10001:10001
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=3s --retries=3 CMD ["python", "-m", "hms.healthcheck"]
CMD ["python", "-m", "hms"]
