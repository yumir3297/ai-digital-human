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

    app.add_middleware(_SafeUnexpectedErrorMiddleware)


class _SafeUnexpectedErrorMiddleware:
    """Pure ASGI boundary that redacts pre-header failures without masking stream truncation."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        response_started = False

        async def send_checked(message):
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, receive, send_checked)
        except Exception as original:
            if response_started:
                # Preserve an interrupted stream; never manufacture a successful
                # terminal event or replace already-sent headers/body.
                raise RuntimeError("ASGI stream terminated after response start.") from None
            if isinstance(original, AppError):
                response = JSONResponse(
                    status_code=original.status_code,
                    content={"error": original.error_code, "message": original.message},
                )
            else:
                request_id = str(uuid4())
                logger.error(
                    "Unhandled request failure request_id=%s exception_type=%s",
                    request_id,
                    type(original).__name__,
                )
                response = JSONResponse(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    content={"error": "internal_server_error", "message": "An unexpected error occurred.", "request_id": request_id},
                )
            original = None
            await response(scope, receive, send)
