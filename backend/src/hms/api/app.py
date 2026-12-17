import logging
import re
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from time import perf_counter
from typing import Annotated, Any, cast
from uuid import uuid4

from fastapi import Depends, FastAPI, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy.engine import Engine
from starlette.middleware.base import RequestResponseEndpoint

from hms.api.contract import load_contract
from hms.api.errors import add_handlers, problem
from hms.api.management import router as management_router
from hms.api.portal import router as portal_router
from hms.api.routes import router
from hms.api.runtime import runtime_for
from hms.config import Settings
from hms.infrastructure.database import build_engine, expected_revisions, schema_ready

logger = logging.getLogger(__name__)
REQUEST_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")


def get_settings(request: Request) -> Settings:
    return cast(Settings, request.app.state.settings)


class ContractApp(FastAPI):
    def openapi(self) -> dict[str, Any]:
        return load_contract()


def create_app(
    settings: Settings,
    *,
    check_database: Callable[[str], bool] | None = None,
    database_engine: Engine | None = None,
) -> FastAPI:
    development = settings.app_env == "development"
    engine = database_engine or build_engine(settings.database_url.get_secret_value())
    revisions = expected_revisions()

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        try:
            yield
        finally:
            engine.dispose()

    app = ContractApp(
        lifespan=lifespan,
        title="HMS",
        version=settings.app_version,
        docs_url="/docs" if development else None,
        redoc_url=None,
        openapi_url="/openapi.json" if development else None,
    )
    app.state.settings = settings
    app.state.runtime = runtime_for(engine, settings)
    add_handlers(app)
    app.include_router(router)
    app.include_router(management_router)
    app.include_router(portal_router)

    @app.middleware("http")
    async def record_request(request: Request, call_next: RequestResponseEndpoint) -> Response:
        upstream_id = request.headers.get("X-Request-Id", "")
        request_id = upstream_id if REQUEST_ID.fullmatch(upstream_id) else uuid4().hex
        request.state.request_id = request_id
        started = perf_counter()
        try:
            response = await call_next(request)
        except Exception:
            response = problem(500, "internal_error", request_id)

        response.headers["X-Request-Id"] = request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        if request.url.path != "/docs":
            response.headers["Content-Security-Policy"] = (
                "default-src 'none'; frame-ancestors 'none'"
            )
        if request.url.path.startswith("/v1/"):
            response.headers["Cache-Control"] = "no-store"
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
            return problem(503, "database_unavailable", request.state.request_id)
        return {"status": "ready"}

    return app
