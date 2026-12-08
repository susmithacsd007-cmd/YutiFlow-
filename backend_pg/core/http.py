import re
from uuid import uuid4

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from sqlalchemy.exc import SQLAlchemyError
from starlette.exceptions import HTTPException

from backend_pg.db.session import UnsafeDatabaseRole
from backend_pg.services.operations import IdempotencyConflict
from fastapi.responses import JSONResponse

SAFE_ID = re.compile(r"[A-Za-z0-9._-]{1,64}")


async def request_id_middleware(request: Request, call_next):
    supplied = request.headers.get("X-Request-ID", "")
    request.state.request_id = supplied if SAFE_ID.fullmatch(supplied) else uuid4().hex
    response = await call_next(request)
    response.headers["X-Request-ID"] = request.state.request_id
    return response


def error_response(request: Request, status: int, code: str, message: str):
    return JSONResponse(status_code=status, content={"detail": {
        "code": code, "message": message, "requestId": getattr(request.state, "request_id", None)
    }})



async def http_error(request, exc):
    if isinstance(exc.detail, dict) and "code" in exc.detail and "message" in exc.detail:
        response = error_response(request, exc.status_code, exc.detail["code"], exc.detail["message"])
    else:
        response = error_response(request, exc.status_code, "http_error", str(exc.detail))
    if exc.headers:
        response.headers.update(exc.headers)
    return response


async def validation_error(request, _exc):
    return error_response(request, 422, "invalid_request", "Check the request fields and try again.")


async def database_error(request, _exc):
    return error_response(request, 503, "database_not_ready", "The database operation is temporarily unavailable.")


async def idempotency_error(request, _exc):
    return error_response(request, 409, "idempotency_conflict", "This request key was already used for different input.")


def register_error_handlers(app):
    app.add_exception_handler(IdempotencyConflict, idempotency_error)
    app.add_exception_handler(HTTPException, http_error)
    app.add_exception_handler(RequestValidationError, validation_error)
    for error in (SQLAlchemyError, UnsafeDatabaseRole):
        app.add_exception_handler(error, database_error)
