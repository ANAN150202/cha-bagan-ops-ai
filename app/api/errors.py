"""Turns DomainError into {error, message, detail} responses with the right status (Section 12).

Owner: Adil.
"""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from core.model.errors import DomainError, ErrorCode

STATUS = {
    ErrorCode.INVALID_INPUT: 422,
    ErrorCode.NOT_FOUND: 404,
    ErrorCode.FORBIDDEN: 403,
    ErrorCode.APPROVAL_MISSING: 409,
    ErrorCode.INVALID_TRANSITION: 409,
    ErrorCode.RECENT_HUMAN_CHANGE: 409,
    ErrorCode.VERIFICATION_MISSING: 409,
    ErrorCode.CONTROLLER_CONFLICT: 409,
    ErrorCode.SOURCE_UNAVAILABLE: 503,
}


def install(app: FastAPI) -> None:
    @app.exception_handler(DomainError)
    async def domain_error(_: Request, exc: DomainError) -> JSONResponse:
        return JSONResponse(status_code=STATUS.get(exc.code, 400), content=exc.to_body())

    @app.exception_handler(RequestValidationError)
    async def bad_request(_: Request, exc: RequestValidationError) -> JSONResponse:
        first = exc.errors()[0] if exc.errors() else {}
        field = ".".join(str(p) for p in first.get("loc", []) if p not in ("query", "path", "body"))
        return JSONResponse(status_code=422, content={
            "error": ErrorCode.INVALID_INPUT.value,
            "message": f"Invalid value for {field or 'the request'}.",
            "detail": first.get("msg", ""),
        })

    @app.exception_handler(Exception)
    async def unexpected(_: Request, exc: Exception) -> JSONResponse:
        # Never send a stack trace to the client.
        return JSONResponse(status_code=500, content={
            "error": "INTERNAL",
            "message": "Something went wrong on the server.",
            "detail": type(exc).__name__,
        })
