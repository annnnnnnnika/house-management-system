import logging
import re
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from time import perf_counter
from typing import Annotated, cast
from uuid import uuid4

from fastapi import Depends, FastAPI, Request, Response
from fastapi.responses import JSONResponse
from starlette.middleware.base import RequestResponseEndpoint

from hms.config import Settings
from hms.infrastructure.database import build_engine, expected_revisions, schema_ready

logger = logging.getLogger(__name__)
REQUEST_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")


def get_settings(request: Request) -> Settings:
    return cast(Settings, request.app.state.settings)


def problem(status: int, title: str, kind: str, request_id: str) -> JSONResponse:
    return JSONResponse(
        {
            "type": f"urn:hms:problem:{kind}",
            "title": title,
            "status": status,
            "detail": title,
            "instance": f"urn:hms:request:{request_id}",
            "request_id": request_id,
        },
        status_code=status,
        media_type="application/problem+json",
    )


def create_app(
    settings: Settings,
    *,
    check_database: Callable[[str], bool] | None = None,
) -> FastAPI:
    development = settings.app_env == "development"
    engine = build_engine(settings.database_url.get_secret_value())
    revisions = expected_revisions()

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        try:
            yield
        finally:
            engine.dispose()

    app = FastAPI(
        lifespan=lifespan,
        title="HMS",
        version=settings.app_version,
        docs_url="/docs" if development else None,
        redoc_url=None,
        openapi_url="/openapi.json" if development else None,
    )
    app.state.settings = settings
    app.state.engine = engine

    @app.middleware("http")
    async def record_request(request: Request, call_next: RequestResponseEndpoint) -> Response:
        upstream_id = request.headers.get("X-Request-Id", "")
        request_id = upstream_id if REQUEST_ID.fullmatch(upstream_id) else uuid4().hex
        request.state.request_id = request_id
        started = perf_counter()
        try:
            response = await call_next(request)
        except Exception:
            response = problem(500, "Internal server error", "internal-error", request_id)

        response.headers["X-Request-Id"] = request_id
        fields = {
            "request_id": request_id,
            "method": request.method,
            "route": getattr(request.scope.get("route"), "path", "unmatched"),
            "status": response.status_code,
            "duration_ms": round((perf_counter() - started) * 1000, 3),
            "version": settings.app_version,
        }
        if response.status_code >= 500:
            logger.error("request_failed", extra=fields)
        else:
            logger.info("request_handled", extra=fields)
        return response

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/version")
    def version(config: Annotated[Settings, Depends(get_settings)]) -> dict[str, str]:
        return {"version": config.app_version, "environment": config.app_env}

    @app.get("/ready", response_model=None)
    def ready(
        request: Request,
        config: Annotated[Settings, Depends(get_settings)],
    ) -> dict[str, str] | JSONResponse:
        available = (
            check_database(config.database_url.get_secret_value())
            if check_database is not None
            else schema_ready(engine, revisions)
        )
        if not available:
            return problem(
                503, "Service unavailable", "database-unavailable", request.state.request_id
            )
        return {"status": "ready"}

    return app
