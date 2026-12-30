"""RFC 7807 Problem Details errors for Incident Command Hub."""

from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


class DomainError(Exception):
    status_code: int = status.HTTP_400_BAD_REQUEST
    error_code: str = "domain-error"
    title: str = "Domain Error"

    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail


class NotFoundError(DomainError):
    status_code = status.HTTP_404_NOT_FOUND
    error_code: str = "not-found"
    title: str = "Resource Not Found"


class InvalidTransitionError(DomainError):
    status_code = status.HTTP_409_CONFLICT
    error_code = "invalid-incident-transition"
    title = "Invalid Incident Lifecycle Transition"


class UnauthorizedAlertError(DomainError):
    status_code = status.HTTP_401_UNAUTHORIZED
    error_code = "unauthorized-alert-token"
    title = "Invalid Alert Ingestion Token"


def register_exception_handlers(app: FastAPI) -> None:
    """Register RFC 7807 Problem Details handlers."""

    @app.exception_handler(DomainError)
    async def handle_domain_error(request: Request, exc: DomainError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            media_type="application/problem+json",
            content={
                "type": f"https://incident-hub.local/problems/{exc.error_code}",
                "title": exc.title,
                "status": exc.status_code,
                "detail": exc.detail,
                "instance": str(request.url.path),
            },
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        request: Request,
        exc: RequestValidationError,
    ) -> JSONResponse:
        details: list[dict[str, Any]] = [
            {
                "loc": [str(item) for item in err.get("loc", ())],
                "msg": err.get("msg", "Invalid input"),
            }
            for err in exc.errors()
        ]
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            media_type="application/problem+json",
            content={
                "type": "https://incident-hub.local/problems/validation-error",
                "title": "Request Validation Failed",
                "status": status.HTTP_422_UNPROCESSABLE_CONTENT,
                "detail": details[0]["msg"] if details else "Invalid input payload.",
                "instance": str(request.url.path),
                "errors": details,
            },
        )
