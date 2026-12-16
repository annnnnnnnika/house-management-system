from dataclasses import dataclass
from typing import Annotated, cast

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.engine import Engine

from hms.api.auth import Auth, Unauthorized
from hms.api.dependencies import Services, compose_services
from hms.api.directory import Directory
from hms.application.ports import Actor
from hms.config import Settings
from hms.infrastructure.cache import SummaryCache
from hms.infrastructure.credentials import ArgonPasswords
from hms.infrastructure.database import PgUnitOfWork

bearer = HTTPBearer(auto_error=False)


@dataclass(frozen=True, slots=True)
class ApiRuntime:
    engine: Engine
    settings: Settings
    auth: Auth
    passwords: ArgonPasswords
    directory: Directory
    services: Services


def runtime_for(engine: Engine, settings: Settings) -> ApiRuntime:
    passwords = ArgonPasswords()
    auth = Auth(engine, settings.signing_secret.get_secret_value(), passwords)
    return ApiRuntime(
        engine,
        settings,
        auth,
        passwords,
        Directory(
            engine,
            SummaryCache(settings.valkey_url.get_secret_value(), settings.summary_ttl)
            if settings.valkey_url
            else None,
            demo_enabled=settings.demo_enabled,
        ),
        compose_services(PgUnitOfWork(engine), passwords, demo_enabled=settings.demo_enabled),
    )


def runtime(request: Request) -> ApiRuntime:
    return cast(ApiRuntime, request.app.state.runtime)


Runtime = Annotated[ApiRuntime, Depends(runtime)]


def identify(
    request: Request,
    rt: Runtime,
    auth: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> Actor:
    if auth is None:
        raise Unauthorized("authentication_required")
    return Actor(rt.auth.verify_access(auth.credentials), request.state.request_id)


Principal = Annotated[Actor, Depends(identify)]
