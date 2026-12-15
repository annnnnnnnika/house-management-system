from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError
from starlette.exceptions import HTTPException

from hms.api.auth import Throttled, Unauthorized
from hms.domain.errors import Conflict, DomainError, Forbidden, HiddenResource, InvalidInput
from hms.infrastructure.database import StorageUnavailable

TITLES = {
    400: "Некорректный JSON",
    401: "Требуется действующий сеанс",
    403: "Действие запрещено",
    404: "Ресурс недоступен",
    409: "Конфликт состояния",
    412: "Версия устарела",
    422: "Ошибка входных данных",
    428: "Укажите If-Match",
    429: "Слишком много попыток",
    500: "Внутренняя ошибка",
    503: "Сервис временно недоступен",
}


class PreconditionRequired(DomainError):
    pass


class FieldProblem(InvalidInput):
    def __init__(self, code: str, field: str) -> None:
        super().__init__(code)
        self.field = field


STATUS = {
    Unauthorized: 401,
    Forbidden: 403,
    HiddenResource: 404,
    Conflict: 409,
    InvalidInput: 422,
    FieldProblem: 422,
    PreconditionRequired: 428,
    Throttled: 429,
    StorageUnavailable: 503,
}


def problem(
    status: int,
    code: str,
    request_id: str,
    *,
    fields: list[dict[str, str]] | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    title = TITLES.get(status, "Ошибка запроса")
    result: dict[str, Any] = {
        "type": f"urn:hms:problem:{code}",
        "title": title,
        "status": status,
        "detail": title,
        "instance": f"urn:hms:request:{request_id}",
        "request_id": request_id,
    }
    if fields:
        result["errors"] = fields
    return JSONResponse(
        result, status_code=status, media_type="application/problem+json", headers=headers
    )


def add_handlers(app: FastAPI) -> None:
    @app.exception_handler(DomainError)
    def domain_error(request: Request, exc: DomainError) -> JSONResponse:
        status = 412 if exc.code == "stale_version" else STATUS.get(type(exc), 500)
        headers = {"WWW-Authenticate": "Bearer"} if status == 401 else {}
        if isinstance(exc, Throttled):
            headers["Retry-After"] = str(exc.seconds)
        # Different missing or unauthorized objects intentionally have one external representation.
        code = "not_found" if status == 404 else exc.code
        fields = [{"field": exc.field, "code": exc.code}] if isinstance(exc, FieldProblem) else None
        return problem(status, code, request.state.request_id, fields=fields, headers=headers)

    @app.exception_handler(RequestValidationError)
    def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        errors = exc.errors()
        if any(err["type"] == "json_invalid" for err in errors):
            return problem(400, "invalid_json", request.state.request_id)
        fields = [
            {"field": ".".join(str(item) for item in err["loc"]), "code": str(err["type"])}
            for err in errors
        ]
        return problem(422, "validation_error", request.state.request_id, fields=fields)

    @app.exception_handler(HTTPException)
    def http_error(request: Request, exc: HTTPException) -> JSONResponse:
        headers = dict(exc.headers) if exc.headers else None
        return problem(
            exc.status_code, f"http_{exc.status_code}", request.state.request_id, headers=headers
        )

    @app.exception_handler(SQLAlchemyError)
    def database_error(request: Request, exc: SQLAlchemyError) -> JSONResponse:
        return problem(503, "database_unavailable", request.state.request_id)
