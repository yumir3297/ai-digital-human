from __future__ import annotations

import logging
from uuid import uuid4

from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse

logger = logging.getLogger(__name__)


class AppError(Exception):
    def __init__(self, message: str, *, error_code: str = "app_error", status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.error_code = error_code
        self.status_code = status_code


class NotFoundError(AppError):
    def __init__(self, message: str) -> None:
        super().__init__(message, error_code="not_found", status_code=status.HTTP_404_NOT_FOUND)


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def handle_app_error(_: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": exc.error_code, "message": exc.message},
        )

    # Starlette re-raises unexpected exceptions after this handler returns. The
    # server's default error middleware would otherwise log a traceback (and its
    # potentially sensitive exception text) even though the response is generic.
    original = app.middleware_stack
    if original is not None:
        raise RuntimeError("Exception handlers must be registered before middleware is built.")

    @app.middleware("http")
    async def suppress_unhandled_tracebacks(request: Request, call_next):
        try:
            return await call_next(request)
        except Exception as exc:
            if isinstance(exc, AppError):
                return JSONResponse(
                    status_code=exc.status_code,
                    content={"error": exc.error_code, "message": exc.message},
                )
            request_id = str(uuid4())
            logger.error(
                "Unhandled request failure request_id=%s exception_type=%s",
                request_id,
                type(exc).__name__,
            )
            return JSONResponse(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                content={"error": "internal_server_error", "message": "An unexpected error occurred.", "request_id": request_id},
            )
