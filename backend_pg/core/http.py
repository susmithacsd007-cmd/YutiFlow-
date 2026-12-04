import re
from uuid import uuid4

from fastapi import Request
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
